from __future__ import annotations

import os
from pathlib import Path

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
