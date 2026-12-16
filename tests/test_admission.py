from datetime import UTC, datetime, timedelta

import pytest

from bedrock_gateway.admission import PolicyDenied, check_request


def test_allowed_text_request_keeps_existing_anthropic_shape(report, request_data):
    original = request_data.copy()
    project, profile = check_request(report, "example", request_data, lambda **kwargs: 10)
    assert project["id"] == "example"
    assert profile["alias"] == request_data["model"]
    assert original == request_data


@pytest.mark.parametrize("project", [None, "another-project"])
def test_request_metadata_cannot_change_key_project(report, request_data, project):
    request_data["metadata"] = {"gateway_project": "example"}
    with pytest.raises(PolicyDenied, match="credential"):
        check_request(report, project, request_data, lambda **kwargs: 10)


@pytest.mark.parametrize("value", [0, -1, 4097, True, "100", None])
def test_output_limit_is_enforced(report, request_data, value):
    request_data["max_tokens"] = value
    with pytest.raises(PolicyDenied):
        check_request(report, "example", request_data, lambda **kwargs: 10)


def test_tool_schemas_and_system_prompt_count_toward_context(report, request_data):
    request_data.update(system="SECRET SYSTEM TEXT", tools=[{"name": "tool", "input_schema": {"description": "BIG TOOL SCHEMA"}}])
    def counter(**kwargs):
        assert "SECRET SYSTEM TEXT" in kwargs["text"]
        assert "BIG TOOL SCHEMA" in kwargs["text"]
        return 32001
    with pytest.raises(PolicyDenied, match="Estimated input"):
        check_request(report, "example", request_data, counter)


def test_tokenizer_failure_does_not_send_request(report, request_data):
    def counter(**kwargs):
        raise RuntimeError("no tokenizer")
    with pytest.raises(PolicyDenied, match="Cannot estimate"):
        check_request(report, "example", request_data, counter)


def test_expired_discovery_is_rejected(report, request_data):
    report["discovered_at"] = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    with pytest.raises(PolicyDenied, match="expired"):
        check_request(report, "example", request_data, lambda **kwargs: 10)


@pytest.mark.parametrize("field", ["api_base", "aws_region_name", "fallbacks", "mock_response", "model_id"])
@pytest.mark.parametrize("source", ["normalized", "raw"])
def test_client_cannot_override_route(report, request_data, field, source):
    if source == "raw":
        request_data["proxy_server_request"] = {"body": {field: "override"}}
    else:
        request_data[field] = "override"
    with pytest.raises(PolicyDenied, match="overrides"):
        check_request(report, "example", request_data, lambda **kwargs: 10)


def test_byte_cap_includes_unicode_input(report, request_data):
    report["projects"]["example"]["policy"]["max_input_bytes"] = 100
    request_data["messages"][0]["content"] = "界" * 100
    with pytest.raises(PolicyDenied) as error:
        check_request(report, "example", request_data, lambda **kwargs: 10)
    assert error.value.status == 413


def test_multimodal_input_is_explicitly_rejected(report, request_data):
    request_data["messages"][0]["content"] = [{"type": "image", "source": {"type": "base64", "data": "xxx"}}]
    with pytest.raises(PolicyDenied, match="text and tool"):
        check_request(report, "example", request_data, lambda **kwargs: 10)
