from __future__ import annotations

import yaml


def render_litellm(report: dict) -> dict:
    if report["mode"] != "live":
        raise ValueError("Demo discovery cannot generate a live gateway configuration")
    models = []
    for project in report["projects"].values():
        for profile in project["profiles"]:
            base = f"bedrock/{profile['base_model']}"
            models.append({
                "model_name": profile["alias"],
                "litellm_params": {
                    # The full application inference profile ARN, so Bedrock
                    # attributes the call to the profile rather than the model.
                    "model": f"bedrock/{profile['transport']}/{profile['profile_arn']}",
                    "aws_region_name": report["region"],
                    "base_model": profile["base_model"],
                    "max_tokens": project["policy"]["max_output_tokens"],
                    # Converse accepts fewer optional parameters than the
                    # Anthropic Messages API. Dropping the unsupported ones
                    # keeps thinking and tool calls working for every model.
                    "drop_params": True,
                },
                "model_info": {
                    "base_model": base, "mode": "chat",
                    "metadata": {"project": project["id"], "profile_arn": profile["profile_arn"], "region": report["region"]},
                },
            })
    if not models:
        raise ValueError("No approved single-region profiles. Review catalog exclusions and approved_model_ids first.")
    return {
        "model_list": models,
        "litellm_settings": {
            "callbacks": ["gateway_hook.policy_hook"],
            "drop_params": False,
            "request_timeout": 180,
            "num_retries": 0,
            "turn_off_message_logging": True,
            "block_requests_for_models_without_pricing": True,
        },
        "router_settings": {"num_retries": 0, "fallbacks": [], "context_window_fallbacks": []},
        "general_settings": {
            "master_key": "os.environ/LITELLM_MASTER_KEY",
            "database_url": "os.environ/DATABASE_URL",
            "disable_spend_logs": False,
            "fail_closed_budget_enforcement": True,
        },
    }


def yaml_text(report: dict) -> str:
    return yaml.safe_dump(render_litellm(report), sort_keys=False)


def iam_policy(report: dict) -> dict:
    profiles = [p for project in report["projects"].values() for p in project["profiles"]]
    profile_arns = sorted({p["profile_arn"] for p in profiles})
    model_arns = sorted({arn for p in profiles for arn in p["model_arns"]})
    if not profiles:
        raise ValueError("Cannot generate IAM policy without approved profiles")
    return {
        "Version": "2012-10-17",
        "Statement": [
            {"Sid": "ListProfilesInApprovedRegion", "Effect": "Allow", "Action": "bedrock:ListInferenceProfiles", "Resource": "*", "Condition": {"StringEquals": {"aws:RequestedRegion": report["region"]}}},
            {"Sid": "ReadApprovedProfiles", "Effect": "Allow", "Action": ["bedrock:GetInferenceProfile", "bedrock:ListTagsForResource"], "Resource": profile_arns, "Condition": {"StringEquals": {"aws:RequestedRegion": report["region"]}}},
            {"Sid": "InvokeApprovedProfiles", "Effect": "Allow", "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"], "Resource": profile_arns, "Condition": {"StringEquals": {"aws:RequestedRegion": report["region"]}}},
            {"Sid": "ModelsOnlyViaApprovedProfiles", "Effect": "Allow", "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"], "Resource": model_arns, "Condition": {"ArnEquals": {"bedrock:InferenceProfileArn": profile_arns}, "StringEquals": {"aws:RequestedRegion": report["region"]}}},
            {"Sid": "DenyInferenceOutsideApprovedRegion", "Effect": "Deny", "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"], "Resource": "*", "Condition": {"StringNotEquals": {"aws:RequestedRegion": report["region"]}}},
        ],
    }
