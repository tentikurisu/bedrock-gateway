"""The gateway hook must load on whatever Python the container image uses."""
from __future__ import annotations

import sys

import pytest


class _BlockTomllib:
    def find_spec(self, name, path=None, target=None):
        if name == "tomllib":
            raise ImportError("tomllib is unavailable in this interpreter")
        return


@pytest.fixture
def without_tomllib(monkeypatch):
    monkeypatch.delitem(sys.modules, "tomllib", raising=False)
    monkeypatch.setattr(sys, "meta_path", [_BlockTomllib()] + list(sys.meta_path))
    for name in [name for name in list(sys.modules) if name.startswith("bedrock_gateway")]:
        monkeypatch.delitem(sys.modules, name, raising=False)
    yield


def test_config_module_loads_without_tomllib(without_tomllib):
    from bedrock_gateway import config

    assert config.read_config is not None
    assert config.read_json is not None


def test_gateway_hook_loads_without_tomllib(without_tomllib):
    """A missing tomllib must not stop the proxy from starting."""
    from gateway_hook import ProjectPolicyHook

    assert ProjectPolicyHook is not None
