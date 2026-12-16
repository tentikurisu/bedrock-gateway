from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta


class PolicyDenied(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


PROMPT_FIELDS = ("messages", "system", "tools", "tool_choice", "thinking", "output_config", "context_management")
FORBIDDEN_OVERRIDES = {
    "api_key", "api_base", "base_url", "aws_region_name", "aws_region", "aws_access_key_id",
    "aws_secret_access_key", "aws_session_token", "aws_role_name", "aws_profile_name",
    "aws_bedrock_runtime_endpoint", "custom_llm_provider", "base_model", "model_list", "model_id",
    "fallbacks", "context_window_fallbacks", "mock_response", "litellm_params",
}


def find_profile(report: dict, alias: str) -> tuple[dict, dict]:
    for project in report["projects"].values():
        for profile in project["profiles"]:
            if profile["alias"] == alias:
                return project, profile
    raise PolicyDenied("Model is not in the approved project catalogue", 403)


def check_catalog_fresh(report: dict, now: datetime | None = None) -> None:
    if report.get("mode") != "live":
        raise PolicyDenied("Demo catalogue cannot authorize real inference", 503)
    discovered = datetime.fromisoformat(report["discovered_at"])
    current = now or datetime.now(UTC)
    if discovered.tzinfo is None or discovered > current + timedelta(minutes=5) or current - discovered > timedelta(hours=report.get("catalog_max_age_hours", 24)):
        raise PolicyDenied("Catalogue expired. Rediscover profiles and restart the gateway.", 503)


def check_request(report: dict, project_id: str | None, data: dict, token_counter) -> tuple[dict, dict]:
    check_catalog_fresh(report)
    project, profile = find_profile(report, data.get("model", ""))
    if not project_id or project_id != project["id"]:
        raise PolicyDenied("This credential does not belong to the model's project", 403)
    policy = project["policy"]
    raw = data.get("proxy_server_request", {}).get("body", {})
    # Inspect the original client body as well as the normalized proxy arguments.
    for source in (data, raw if isinstance(raw, dict) else {}):
        if FORBIDDEN_OVERRIDES.intersection(source):
            raise PolicyDenied("Client provider/routing overrides are disabled", 403)
    if "max_tokens" in data:
        output = data["max_tokens"]
        if isinstance(output, bool) or not isinstance(output, int) or output <= 0:
            raise PolicyDenied("A positive integer max_tokens is required")
    else:
        # The deployment's own default is the project limit, so an omitted
        # value is bounded by the same number.
        output = policy["max_output_tokens"]
    if output > policy["max_output_tokens"]:
        raise PolicyDenied(f"max_tokens exceeds this project's {policy['max_output_tokens']} output limit")
    prompt = {field: data[field] for field in PROMPT_FIELDS if field in data}
    serialized = json.dumps(prompt, ensure_ascii=False, separators=(",", ":"))
    if len(serialized.encode("utf-8")) > policy["max_input_bytes"]:
        raise PolicyDenied("Input exceeds this project's byte limit", 413)
    # Multimodal payloads cannot be bounded reliably with a text tokenizer.
    def inspect(value):
        if isinstance(value, dict):
            if value.get("type") in {"image", "document", "input_audio", "audio", "video", "file"}:
                raise PolicyDenied("This proof of concept supports text and tool calls only")
            for child in value.values():
                inspect(child)
        elif isinstance(value, list):
            for child in value:
                inspect(child)
    inspect(prompt)
    try:
        count = token_counter(model=f"bedrock/{profile['base_model']}", text=serialized)
    except Exception as error:
        raise PolicyDenied("Cannot estimate context size; request was not sent", 503) from error
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise PolicyDenied("Tokenizer did not return a usable estimate", 503)
    if count > policy["max_estimated_input_tokens"]:
        raise PolicyDenied(f"Estimated input {count} exceeds this project's {policy['max_estimated_input_tokens']} token limit")
    return project, profile
