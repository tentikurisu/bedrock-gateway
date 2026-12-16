from __future__ import annotations

import os

import pytest

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "true")
os.environ.setdefault("AWS_EC2_METADATA_DISABLED", "true")


@pytest.fixture
def report():
    from bedrock_gateway.demo import DemoBedrock, demo_config
    from bedrock_gateway.discovery import discover
    return discover(demo_config(), DemoBedrock())


@pytest.fixture
def request_data(report):
    return {
        "model": report["projects"]["example"]["profiles"][0]["alias"],
        "max_tokens": 256, "messages": [{"role": "user", "content": "Hello"}],
    }


@pytest.fixture
def bedrock_request(monkeypatch):
    """Capture the real provider's outgoing request, stopping before network I/O."""
    from litellm.llms.bedrock.chat import converse_handler, invoke_handler

    captured: list[dict] = []

    class Captured(Exception):
        pass

    class AsyncClient:
        async def post(self, url=None, headers=None, data=None, **kwargs):
            captured.append({"url": url, "data": data})
            raise Captured("Offline Bedrock transport intercepted")

    class SyncClient:
        def post(self, url=None, headers=None, data=None, **kwargs):
            captured.append({"url": url, "data": data})
            raise Captured("Offline Bedrock transport intercepted")

    monkeypatch.setattr(invoke_handler, "get_async_httpx_client", lambda *a, **k: AsyncClient())
    monkeypatch.setattr(converse_handler, "get_httpx_client", lambda *a, **k: SyncClient())
    monkeypatch.setattr(converse_handler, "get_async_httpx_client", lambda *a, **k: AsyncClient())
    # Signing uses synthetic credentials; these transports never access AWS.
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAIOSFODNN7EXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-west-2")
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    return captured
