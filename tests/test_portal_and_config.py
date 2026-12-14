from copy import deepcopy

import httpx
import pytest
from fastapi.testclient import TestClient

from bedrock_gateway.admin import CLIENT_ROUTES, claude_environment, provision
from bedrock_gateway.config import ConfigError, read_config, write_config
from bedrock_gateway.demo import demo_config, demo_report
from bedrock_gateway.portal import create_app


def test_demo_screen_and_catalog_work_without_credentials():
    client = TestClient(create_app(demo_report()))
    assert client.get("/").status_code == 200
    response = client.get("/api/catalog")
    assert response.json()["mode"] == "demo"
    assert len(response.json()["projects"][0]["profiles"]) == 2
    assert response.headers["cache-control"] == "no-store"


def test_live_catalog_requires_key_and_filters_against_real_model_list(report):
    def upstream(request):
        assert request.headers["authorization"] == "Bearer sk-project"
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": report["projects"]["example"]["profiles"][0]["alias"]}]})
        return httpx.Response(200, json={"info": {"metadata": {"gateway_project": "example"}, "spend": 1, "max_budget": 10}})
    client = TestClient(create_app(report, transport=httpx.MockTransport(upstream)))
    assert client.get("/api/catalog").status_code == 401
    response = client.get("/api/catalog", headers={"Authorization": "Bearer sk-project"})
    assert response.status_code == 200
    assert len(response.json()["projects"][0]["profiles"]) == 1
    assert "sk-project" not in response.text


def test_unknown_project_key_has_no_catalog_access(report):
    def upstream(request):
        return httpx.Response(200, json={"data": [], "info": {"metadata": {"gateway_project": "unknown"}}})
    client = TestClient(create_app(report, transport=httpx.MockTransport(upstream)))
    assert client.get("/api/catalog", headers={"Authorization": "Bearer sk-project"}).status_code == 403


def test_claude_launch_uses_gateway_and_pins_all_tiers(monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "old-secret")
    env = claude_environment({"models": ["example-alias"], "key": "sk-project", "gateway_url": "http://127.0.0.1:4000", "max_output_tokens": 4096}, "example-alias")
    assert "CLAUDE_CODE_USE_BEDROCK" not in env
    assert "ANTHROPIC_API_KEY" not in env
    assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:4000"
    assert env["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "example-alias"
    assert env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "4096"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "sk-project"


def test_config_roundtrip_and_wildcard_approval_rejected(tmp_path):
    path = tmp_path / "projects.toml"
    config = demo_config()
    write_config(path, config)
    assert read_config(path) == config
    config["projects"]["example"]["approved_model_ids"] = ["anthropic.*"]
    with pytest.raises(ConfigError, match="exact"):
        write_config(path, config)


def test_claude_can_launch_in_a_selected_code_folder(monkeypatch, tmp_path):
    from bedrock_gateway.admin import launch_claude
    monkeypatch.setattr("shutil.which", lambda command: "/test/claude")
    calls = []
    def call(command, **kwargs):
        calls.append((command, kwargs))
        return 0
    monkeypatch.setattr("subprocess.call", call)
    project = {"models": ["example-alias"], "key": "sk-project", "gateway_url": "http://127.0.0.1:4000"}
    assert launch_claude(project, "example-alias", [], cwd=tmp_path) == 0
    assert calls[0][1]["cwd"] == tmp_path.resolve()


def test_provisioning_uses_team_budget_and_scoped_keys_without_revealing_secret(report, tmp_path):
    requests = []
    def upstream(request):
        import json
        requests.append((request.url.path, json.loads(request.content) if request.content else {}))
        if request.url.path == "/team/info":
            return httpx.Response(404, json={"error": "not found"})
        if request.url.path == "/key/generate":
            return httpx.Response(200, json={"key": "sk-generated"})
        return httpx.Response(200, json={})
    client = httpx.Client(base_url="http://test", transport=httpx.MockTransport(upstream))
    path = tmp_path / "keys.json"
    provision(report, "http://test", "sk-admin", path, client)
    key_request = next(body for route, body in requests if route == "/key/generate")
    assert key_request["team_id"] == "bgw-example"
    assert key_request["max_budget"] == 10
    assert key_request["models"]
    assert key_request["allowed_routes"] == CLIENT_ROUTES
    assert "/bedrock/*" not in CLIENT_ROUTES
    requests.clear()
    provision(report, "http://test", "sk-admin", path, client)
    assert any(route == "/key/update" for route, _ in requests)
    assert not any(route == "/key/generate" for route, _ in requests)
