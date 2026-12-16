"""Contract with the pinned LiteLLM: how an application inference profile reaches Bedrock.

An application inference profile ARN ends in an opaque profile id, so it names no
provider. LiteLLM 1.113.4 cannot resolve a provider from it, refuses the invoke
route and requires the converse route. These tests pin that contract offline, so a
LiteLLM upgrade cannot silently break every request. No AWS call is made.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import urllib.parse

import pytest

litellm = pytest.importorskip("litellm")

from litellm import Router

from bedrock_gateway.render import render_litellm

PROFILE_ARN = "arn:aws:bedrock:eu-west-2:111122223333:application-inference-profile/demohaiku001"
ENCODED_ARN = urllib.parse.quote(PROFILE_ARN, safe="")
CONVERSE_URL = f"https://bedrock-runtime.eu-west-2.amazonaws.com/model/{ENCODED_ARN}/converse"


class _Captured(Exception):
    """Stops the request before any network I/O."""


@pytest.fixture
def bedrock_request(monkeypatch):
    """Capture the HTTP request LiteLLM would send to the Bedrock runtime."""
    captured: list[dict] = []

    class AsyncClient:
        async def post(self, url=None, headers=None, data=None, **kwargs):
            captured.append({"url": url, "data": data})
            raise _Captured(url)

    class SyncClient:
        def post(self, url=None, headers=None, data=None, **kwargs):
            captured.append({"url": url, "data": data})
            raise _Captured(url)

    from litellm.llms.bedrock.chat import converse_handler, invoke_handler

    monkeypatch.setattr(invoke_handler, "get_async_httpx_client", lambda *a, **k: AsyncClient())
    monkeypatch.setattr(converse_handler, "get_httpx_client", lambda *a, **k: SyncClient())
    monkeypatch.setattr(converse_handler, "get_async_httpx_client", lambda *a, **k: AsyncClient())
    # Signing needs credentials but never reaches the network.
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAIOSFODNN7EXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-west-2")
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    return captured


def _router(entries):
    return Router(model_list=entries, num_retries=0)


def _call(router, model, **kwargs):
    """Make one completion. The fake transport raises to stop before the network."""
    with contextlib.suppress(Exception):
        asyncio.run(
            router.acompletion(
                model=model,
                messages=[{"role": "user", "content": "Hello"}],
                max_tokens=64,
                **kwargs,
            )
        )


def _call_strict(router, model, **kwargs):
    """Make one completion and let the refusal surface."""
    return asyncio.run(
        router.acompletion(
            model=model,
            messages=[{"role": "user", "content": "Hello"}],
            max_tokens=64,
            **kwargs,
        )
    )


def test_render_routes_every_profile_through_the_converse_route(report):
    """Application inference profile ARNs must not use the invoke route."""
    config = render_litellm(report)
    assert config["model_list"]
    for entry in config["model_list"]:
        model = entry["litellm_params"]["model"]
        assert model.startswith("bedrock/converse/"), model
        assert ":application-inference-profile/" in model
        assert entry["litellm_params"]["aws_region_name"] == "eu-west-2"


def test_invoke_route_is_refused_for_an_application_inference_profile_arn(bedrock_request):
    """LiteLLM cannot resolve a provider from an opaque profile id."""
    entries = [
        {
            "model_name": "profile",
            "litellm_params": {
                "model": f"bedrock/invoke/{PROFILE_ARN}",
                "aws_region_name": "eu-west-2",
                "base_model": "anthropic.claude-3-5-haiku-20241022-v1:0",
            },
        }
    ]
    with pytest.raises(litellm.NotFoundError) as error:
        _call_strict(_router(entries), "profile")
    assert "converse" in str(error.value).lower(), str(error.value)


def test_converse_route_sends_the_full_profile_arn_and_region(bedrock_request, report):
    """The Bedrock request must carry the whole ARN, not a bare profile id."""
    config = render_litellm(report)
    _call(_router(config["model_list"]), config["model_list"][0]["model_name"])
    assert bedrock_request, "LiteLLM did not attempt a Bedrock request"
    assert bedrock_request[0]["url"] == CONVERSE_URL


def test_converse_body_keeps_thinking_and_tools_for_an_arn_routed_claude_model(bedrock_request, report):
    """drop_params must not silently strip Claude Code's richer request fields."""
    config = render_litellm(report)
    for entry in config["model_list"]:
        entry["litellm_params"]["drop_params"] = True
    _call(
        _router(config["model_list"]),
        config["model_list"][0]["model_name"],
        thinking={"type": "enabled", "budget_tokens": 1024},
        tools=[
            {
                "type": "function",
                "function": {"name": "get_weather", "description": "w", "parameters": {"type": "object", "properties": {}}},
            }
        ],
    )
    assert bedrock_request
    body = json.loads(bedrock_request[0]["data"])
    assert body["messages"][0]["content"][0]["text"] == "Hello"
    assert body["inferenceConfig"]["maxTokens"] == 64
    assert body["additionalModelRequestFields"]["thinking"]["budget_tokens"] == 1024
    assert body["toolConfig"]["tools"][0]["toolSpec"]["name"] == "get_weather"
