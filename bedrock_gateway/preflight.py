"""Offline capability audit for the approved models.

LiteLLM must be able to tokenise, price and route every approved model. Where it
cannot, the gateway answers 503 (no tokenizer) or 403 (no pricing) instead of
calling Bedrock. Those failures are cheap to find here and expensive to find in
front of a user, so this check runs before the first request.

The audit needs LiteLLM itself. The gateway container has it; the host tool does
not, so the same command can be run inside the container.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

SAMPLE = "Preflight sample prompt for the tokenizer."


def route_for(profile_arn: str) -> str:
    """The LiteLLM route that reaches a Bedrock profile.

    An application inference profile ARN ends in an opaque id that names no
    provider, so LiteLLM cannot resolve one and refuses the invoke route.
    """
    return "converse" if ":application-inference-profile/" in profile_arn else "invoke"


def check_model(base_model: str, profile_arn: str, litellm_module) -> dict:
    """Report whether LiteLLM can tokenise, price and route one approved model."""
    problems: list[str] = []
    route = route_for(profile_arn)
    if route != "converse":
        problems.append("an application inference profile must use the converse route")

    try:
        count = litellm_module.token_counter(model=f"bedrock/{base_model}", text=SAMPLE)
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            problems.append("the tokenizer returned no usable estimate")
    except Exception as error:
        problems.append(f"no tokenizer: {type(error).__name__}: {error}")

    try:
        info = litellm_module.get_model_info(f"bedrock/{base_model}")
        if not info.get("input_cost_per_token") or not info.get("output_cost_per_token"):
            problems.append("the local cost map has no token pricing")
    except Exception as error:
        problems.append(f"no pricing: {type(error).__name__}: {error}")

    return {
        "base_model": base_model,
        "profile_arn": profile_arn,
        "route": route,
        "problems": problems,
        "usable": not problems,
    }


def audit(catalogue: dict, litellm_module=None) -> list[dict]:
    """Audit every approved profile in a catalogue."""
    if litellm_module is None:
        import litellm as litellm_module
    results = []
    for project in catalogue.get("projects", {}).values():
        for profile in project.get("profiles", []):
            results.append(check_model(profile["base_model"], profile["profile_arn"], litellm_module))
    return results


def pricing_gate(catalogue: dict, litellm_module=None) -> list[dict]:
    """Ask LiteLLM's own pricing gate whether every alias may be called."""
    if litellm_module is None:
        import litellm as litellm_module
    from litellm import Router
    from litellm.proxy.auth.auth_checks import model_has_no_cost_mapping

    from .render import render_litellm

    config = render_litellm(catalogue)
    router = Router(model_list=config["model_list"], num_retries=0)
    results = []
    for entry in config["model_list"]:
        blocked = model_has_no_cost_mapping(model=entry["model_name"], llm_router=router)
        results.append({
            "alias": entry["model_name"],
            "base_model": entry["model_info"]["base_model"],
            "callable": not blocked,
            "problem": "LiteLLM cannot price this alias, so every request would be refused" if blocked else "",
        })
    router.reset()
    return results


def format_report(results: list[dict], gates: list[dict]) -> str:
    lines = []
    for item in results:
        state = "OK" if item["usable"] else "NOT USABLE"
        lines.append(f"  [{state}] {item['base_model']} via {item['route']}")
        for problem in item["problems"]:
            lines.append(f"      - {problem}")
    for item in gates:
        state = "OK" if item["callable"] else "REFUSED"
        lines.append(f"  [{state}] {item['alias']} ({item['base_model']})")
        if item["problem"]:
            lines.append(f"      - {item['problem']}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Audit the approved models against the pinned LiteLLM")
    parser.add_argument("--catalog", type=Path, default=Path("state/catalog.json"), help="Catalogue to audit")
    arguments = parser.parse_args(argv)
    if not arguments.catalog.exists():
        print(f"No catalogue at {arguments.catalog}. Run discover first.")
        return 1
    catalogue = json.loads(arguments.catalog.read_text(encoding="utf-8"))
    if catalogue.get("mode") != "live":
        print("The catalogue is synthetic. Run discover against AWS before checking approved models.")
        return 1
    try:
        results = audit(catalogue)
        gates = pricing_gate(catalogue)
    except ImportError as error:
        print(f"LiteLLM is needed for this audit: {error}")
        print("Install litellm[proxy]==1.113.4 locally, or run it in the gateway container:")
        print("  docker compose exec gateway python -m bedrock_gateway.preflight --catalog /app/state/catalog.json")
        return 1
    print(f"Preflight for {catalogue.get('region', 'unknown')} ({catalogue.get('mode', 'unknown')} catalogue)")
    print(format_report(results, gates))
    failed = [item for item in results if not item["usable"]] + [item for item in gates if not item["callable"]]
    if failed:
        print(f"\n{len(failed)} approved model(s) cannot be served. Fix or unapprove them before starting the gateway.")
        return 1
    print("\nEvery approved model can be tokenised, priced and routed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
