from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime


def parse_arn(value: str) -> tuple[str, str, str, str]:
    parts = value.split(":", 5)
    if len(parts) != 6 or parts[0] != "arn" or parts[2] != "bedrock":
        raise ValueError("Not a Bedrock ARN")
    return parts[1], parts[3], parts[4], parts[5]


def verify_regional_profile(detail: dict, region: str) -> tuple[str, list[str]]:
    """Check actual destinations; the profile's own ARN region is insufficient."""
    partition, source_region, account, resource = parse_arn(detail.get("inferenceProfileArn", ""))
    if source_region != region or not resource.startswith("application-inference-profile/") or not re.fullmatch(r"\d{12}", account):
        raise ValueError("An application inference profile in the configured region is required")
    if detail.get("type") != "APPLICATION" or detail.get("status") != "ACTIVE":
        raise ValueError("Profile must be ACTIVE and APPLICATION type")
    destinations = detail.get("models", [])
    if not destinations:
        raise ValueError("Profile has no verifiable destinations")
    model_ids, model_arns = set(), []
    for item in destinations:
        arn = item.get("modelArn", "")
        target_partition, target_region, target_account, target_resource = parse_arn(arn)
        if target_partition != partition or target_region != region:
            raise ValueError(f"Destination leaves {region}: {target_region}")
        if target_account or not target_resource.startswith("foundation-model/"):
            raise ValueError("Every destination must resolve directly to a regional foundation model")
        model_id = target_resource.removeprefix("foundation-model/")
        if not model_id or model_id.startswith(("us.", "eu.", "global.", "apac.", "au.", "jp.")):
            raise ValueError("Cross-region model identifier is not permitted")
        model_ids.add(model_id)
        model_arns.append(arn)
    if len(model_ids) != 1:
        raise ValueError("A profile must target one consistent foundation model")
    return model_ids.pop(), sorted(set(model_arns))


def alias_for(project: str, base_model: str) -> str:
    """A stable alias for one model within a project.

    It is derived from the model rather than from the profile, so pointing a
    project at a different application inference profile that serves the same
    model keeps the alias, and every client pinned to it keeps working.
    """
    slug = re.sub(r"[^a-z0-9]+", "-", base_model.lower()).strip("-")[:42] or "model"
    suffix = hashlib.sha256(f"{project}--{base_model}".encode()).hexdigest()[:10]
    return f"{project}--{slug}--{suffix}"


def discover(config: dict, client, *, mode: str = "live") -> dict:
    summaries, token = [], None
    while True:
        args = {"typeEquals": "APPLICATION", "maxResults": 100}
        if token:
            args["nextToken"] = token
        page = client.list_inference_profiles(**args)
        summaries.extend(page.get("inferenceProfileSummaries", []))
        token = page.get("nextToken")
        if not token:
            break
    report = {
        "schema_version": 1, "mode": mode, "region": config["region"],
        "discovered_at": datetime.now(UTC).isoformat(),
        "profile_recheck_seconds": config.get("profile_recheck_seconds", 60),
        "catalog_max_age_hours": config.get("catalog_max_age_hours", 24),
        "projects": {},
    }
    details, tags = {}, {}
    for project_id, policy in config["projects"].items():
        project = {"id": project_id, "policy": policy.copy(), "profiles": [], "excluded": []}
        report["projects"][project_id] = project
        found = set()
        eligible: dict[str, list[dict]] = {}
        for summary in summaries:
            arn = summary.get("inferenceProfileArn", "")
            try:
                explicit = policy.get("profile_arns", [])
                if explicit:
                    if arn not in explicit:
                        continue
                else:
                    if arn not in tags:
                        tags[arn] = {item["key"]: item["value"] for item in client.list_tags_for_resource(resourceARN=arn).get("tags", [])}
                    if tags[arn].get(policy["tag_key"]) != policy["tag_value"]:
                        continue
                found.add(arn)
                if arn not in details:
                    details[arn] = client.get_inference_profile(inferenceProfileIdentifier=arn)
                detail = details[arn]
                if detail.get("inferenceProfileArn") != arn:
                    raise ValueError("AWS returned an unexpected profile ARN")
                base_model, model_arns = verify_regional_profile(detail, config["region"])
                if base_model not in policy.get("approved_model_ids", []):
                    project["excluded"].append({"profile_arn": arn, "base_model": base_model, "reason": "Model ID needs administrator approval"})
                    continue
                alias = alias_for(project_id, base_model)
                entry = {
                    "alias": alias, "name": detail["inferenceProfileName"],
                    "profile_arn": arn, "profile_id": detail["inferenceProfileId"],
                    "base_model": base_model, "model_arns": model_arns,
                    "region": config["region"],
                    # An application inference profile ARN ends in an opaque
                    # profile id, so it names no provider. LiteLLM cannot resolve
                    # a provider from it and refuses the invoke route, so every
                    # approved profile is reached through the converse route.
                    "transport": "converse",
                }
                eligible.setdefault(base_model, []).append(entry)
            except Exception as error:
                # A failed read must never silently grant access. Keep errors visible
                # in the administrator report, without persisting credentials.
                project["excluded"].append({"profile_arn": arn, "reason": f"Cannot approve profile: {type(error).__name__}: {error}"})
        for base_model, candidates in sorted(eligible.items()):
            if len(candidates) == 1:
                project["profiles"].append(candidates[0])
            else:
                for candidate in sorted(candidates, key=lambda item: item["profile_arn"]):
                    project["excluded"].append({
                        "profile_arn": candidate["profile_arn"], "base_model": base_model,
                        "reason": "Ambiguous model route: multiple eligible profiles serve this model; select exactly one application profile ARN",
                    })
        for missing in sorted(set(policy.get("profile_arns", [])) - found):
            project["excluded"].append({"profile_arn": missing, "reason": "Explicit profile was not found in this region/account"})
        project["profiles"].sort(key=lambda item: item["alias"])
    return report
