"""Runs against the pinned, real LiteLLM when installed. No AWS inference."""
import asyncio

import pytest

litellm = pytest.importorskip("litellm")

from fastapi import HTTPException
from litellm import CustomLLM
from litellm.proxy._types import UserAPIKeyAuth
from litellm.proxy.auth.route_checks import RouteChecks

from bedrock_gateway.admin import CLIENT_ROUTES
from bedrock_gateway.demo import DemoBedrock
from gateway_hook import ProjectPolicyHook


def test_real_litellm_hook_accepts_project_key_and_rechecks_regional_destinations(report, request_data):
    hook = ProjectPolicyHook(report=report, bedrock_client=DemoBedrock(), counter=lambda **kwargs: 10)
    key = UserAPIKeyAuth(api_key="sk-project", team_id="bgw-example", metadata={"gateway_project": "example"})
    result = asyncio.run(hook.async_pre_call_hook(key, None, request_data, "anthropic_messages"))
    assert result is request_data
    assert len(hook.checked) == 1
    listed = asyncio.run(hook.async_filter_listed_models(key, [request_data["model"], "other-project"]))
    assert listed == [request_data["model"]]


def test_profile_region_change_is_blocked_before_inference(report, request_data):
    client = DemoBedrock()
    for detail in client.details.values():
        detail["models"].append({"modelArn": "arn:aws:bedrock:us-east-1::foundation-model/test"})
    hook = ProjectPolicyHook(report=report, bedrock_client=client, counter=lambda **kwargs: 10)
    key = UserAPIKeyAuth(api_key="sk-project", team_id="bgw-example", metadata={"gateway_project": "example"})
    with pytest.raises(HTTPException) as error:
        asyncio.run(hook.async_pre_call_hook(key, None, request_data, "anthropic_messages"))
    assert error.value.status_code == 503


def test_admin_can_inspect_catalog_but_cannot_use_admin_key_for_inference(report, request_data):
    hook = ProjectPolicyHook(report=report, bedrock_client=DemoBedrock(), counter=lambda **kwargs: 10)
    key = UserAPIKeyAuth(api_key="sk-admin", user_role="proxy_admin")
    assert asyncio.run(hook.async_filter_listed_models(key, [request_data["model"]])) == [request_data["model"]]
    with pytest.raises(HTTPException) as error:
        asyncio.run(hook.async_pre_call_hook(key, None, request_data, "anthropic_messages"))
    assert error.value.status_code == 403


@pytest.mark.parametrize("route,allowed", [("/v1/messages", True), ("/v1/models", True), ("/key/info", True), ("/bedrock/model/arbitrary/invoke", False), ("/key/generate", False), ("/chat/completions", False)])
def test_real_litellm_route_allowlist_excludes_native_bypass_routes(route, allowed):
    key = UserAPIKeyAuth(api_key="sk-project", allowed_routes=CLIENT_ROUTES)
    assert RouteChecks.key_allowed_routes_grant(route, key) is allowed


@pytest.fixture
def proxy_client(report, monkeypatch, request):
    """The real LiteLLM proxy, router and hook, with the backend and auth mocked."""
    import httpx
    from litellm import Router
    from litellm.proxy import proxy_server as proxy
    from litellm.proxy.auth.user_api_key_auth import user_api_key_auth

    from bedrock_gateway.render import render_litellm

    config = render_litellm(report)
    if getattr(request, "param", "mock") == "mock":
        for entry in config["model_list"]:
            entry["litellm_params"]["mock_response"] = "Gateway test passed"
    router = Router(model_list=config["model_list"], num_retries=0)
    monkeypatch.setattr(proxy, "llm_router", router)
    monkeypatch.setattr(proxy, "llm_model_list", config["model_list"])
    monkeypatch.setattr(proxy, "general_settings", {})
    hook = ProjectPolicyHook(report=report, bedrock_client=DemoBedrock(), counter=lambda **kwargs: 10)
    monkeypatch.setattr(litellm, "callbacks", [hook])

    async def auth():
        return UserAPIKeyAuth(api_key="sk-project", team_id="bgw-example", metadata={"gateway_project": "example"}, models=[m["model_name"] for m in config["model_list"]])

    previous = proxy.app.dependency_overrides.copy()
    proxy.app.dependency_overrides[user_api_key_auth] = auth

    def client():
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=proxy.app), base_url="http://test")

    yield client, config

    proxy.app.dependency_overrides.clear()
    proxy.app.dependency_overrides.update(previous)
    router.reset()


def test_real_proxy_messages_endpoint_executes_hook_and_returns_anthropic_shape(proxy_client):
    """Real ASGI route/router/hook; AWS/auth/database are deliberately mocked."""
    client_factory, config = proxy_client

    async def exercise():
        async with client_factory() as client:
            for model in config["model_list"]:
                payload = {"model": model["model_name"], "max_tokens": 128, "messages": [{"role": "user", "content": "Hello"}]}
                response = await client.post("/v1/messages", json=payload)
                assert response.status_code == 200, response.text
                assert response.json()["type"] == "message"
                assert response.json()["content"][0]["text"] == "Gateway test passed"
                response = await client.post("/v1/messages", json={**payload, "max_tokens": 999999})
                assert response.status_code == 400
                assert "output limit" in response.text

    asyncio.run(exercise())


@pytest.mark.parametrize("proxy_client", ["bedrock"], indirect=True)
@pytest.mark.parametrize("stream", [False, True])
def test_messages_model_id_override_is_denied_before_bedrock_dispatch(proxy_client, bedrock_request, stream):
    """Real ASGI route, hook, router and provider; only auth/AWS I/O are replaced."""
    from urllib.parse import quote

    client_factory, config = proxy_client
    selected = config["model_list"][0]
    approved_arn = selected["litellm_params"]["model"].removeprefix("bedrock/converse/")
    other_arn = "arn:aws:bedrock:eu-west-2:111122223333:application-inference-profile/unapproved001"

    async def exercise():
        async with client_factory() as client:
            payload = {"model": selected["model_name"], "max_tokens": 64, "messages": [{"role": "user", "content": "Hello"}]}
            # A control request proves this alias would reach the actual Bedrock
            # adapter. The transport deliberately fails before any network I/O.
            control = await client.post("/v1/messages", json=payload)
            assert control.status_code >= 500, control.text
            assert bedrock_request
            assert bedrock_request[-1]["url"] == f"https://bedrock-runtime.eu-west-2.amazonaws.com/model/{quote(approved_arn, safe='')}/converse"
            bedrock_request.clear()

            denied = await client.post("/v1/messages", json={**payload, "stream": stream, "model_id": other_arn})
            assert denied.status_code == 403, denied.text
            assert "provider/routing overrides" in denied.text
            assert "message_start" not in denied.text
            assert bedrock_request == [], "Rejected request reached the Bedrock transport"

    asyncio.run(exercise())


class _StreamingProvider(CustomLLM):
    """A provider that streams, so the proxy's Anthropic SSE path is exercised."""

    def completion(self, *args, **kwargs):
        raise NotImplementedError

    async def acompletion(self, *args, **kwargs):
        raise NotImplementedError

    @staticmethod
    def _chunk(text: str) -> dict:
        return {"text": text, "tool_use": None, "is_finished": False, "finish_reason": "", "usage": None, "index": 0}

    def streaming(self, *args, **kwargs):
        yield self._chunk("Gateway stream passed")

    async def astreaming(self, *args, **kwargs):
        yield self._chunk("Gateway stream passed")


def test_proxy_streams_anthropic_sse_and_refuses_a_breach_before_streaming(report, monkeypatch):
    """The real Anthropic SSE wire format, and the policy gate in front of it."""
    import httpx
    from litellm import Router, custom_provider_map
    from litellm.proxy import proxy_server as proxy
    from litellm.proxy.auth.user_api_key_auth import user_api_key_auth

    from bedrock_gateway.render import render_litellm

    custom_provider_map.append({"provider": "gatewaystream", "custom_handler": _StreamingProvider()})
    config = render_litellm(report)
    for entry in config["model_list"]:
        # Keep the alias and base model so the project policy still applies.
        entry["litellm_params"]["model"] = "gatewaystream/probe"
        entry["litellm_params"]["custom_llm_provider"] = "gatewaystream"
    router = Router(model_list=config["model_list"], num_retries=0)
    monkeypatch.setattr(proxy, "llm_router", router)
    monkeypatch.setattr(proxy, "llm_model_list", config["model_list"])
    monkeypatch.setattr(proxy, "general_settings", {})
    hook = ProjectPolicyHook(report=report, bedrock_client=DemoBedrock(), counter=lambda **kwargs: 10)
    monkeypatch.setattr(litellm, "callbacks", [hook])

    async def auth():
        return UserAPIKeyAuth(api_key="sk-project", team_id="bgw-example", metadata={"gateway_project": "example"}, models=[m["model_name"] for m in config["model_list"]])

    previous = proxy.app.dependency_overrides.copy()
    proxy.app.dependency_overrides[user_api_key_auth] = auth
    model = config["model_list"][0]["model_name"]
    try:
        async def exercise():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=proxy.app), base_url="http://test") as client:
                payload = {"model": model, "max_tokens": 128, "stream": True, "messages": [{"role": "user", "content": "Hello"}]}
                response = await client.post("/v1/messages", json=payload)
                assert response.status_code == 200, response.text
                assert response.headers.get("content-type", "").startswith("text/event-stream")
                assert "event: message_start" in response.text
                assert "Gateway stream passed" in response.text
                denied = await client.post("/v1/messages", json={**payload, "max_tokens": 999999})
                assert denied.status_code == 400, denied.text
                assert "output limit" in denied.text
                assert "message_start" not in denied.text

        asyncio.run(exercise())
    finally:
        proxy.app.dependency_overrides.clear()
        proxy.app.dependency_overrides.update(previous)
        custom_provider_map[:] = [item for item in custom_provider_map if item.get("provider") != "gatewaystream"]
        router.reset()
