"""Re-running the wizard must not silently reset policy that was set by hand."""
from __future__ import annotations

import pytest

from bedrock_gateway.config import read_config, write_config
from bedrock_gateway.onboarding import DEFAULTS, apply_project_policy

BASE = {
    "region": "eu-west-2",
    "projects": {
        "payments": {
            "display_name": "Payments development",
            "profile_arns": ["arn:aws:bedrock:eu-west-2:111122223333:application-inference-profile/abc"],
            "approved_model_ids": ["anthropic.claude-3-5-haiku-20241022-v1:0"],
            "budget_usd": 25.0, "budget_duration": "30d",
            "max_estimated_input_tokens": 64000, "max_output_tokens": 8192,
            "max_input_bytes": 2000000, "rpm_limit": 60, "max_parallel_requests": 8,
        }
    },
}


def test_unanswered_fields_keep_their_current_value():
    config = apply_project_policy(BASE, "payments", {"display_name": "Payments", "budget_usd": 25.0})
    policy = config["projects"]["payments"]
    assert policy["budget_usd"] == 25.0
    assert policy["max_output_tokens"] == 8192
    assert policy["max_estimated_input_tokens"] == 64000
    assert policy["max_input_bytes"] == 2000000
    assert policy["rpm_limit"] == 60
    assert policy["max_parallel_requests"] == 8
    assert policy["budget_duration"] == "30d"
    assert policy["profile_arns"] == BASE["projects"]["payments"]["profile_arns"]
    assert policy["approved_model_ids"] == BASE["projects"]["payments"]["approved_model_ids"]


def test_a_new_project_gets_the_documented_defaults():
    config = apply_project_policy({"region": "eu-west-2", "projects": {}}, "payments", {"display_name": "Payments"})
    policy = config["projects"]["payments"]
    assert policy["max_input_bytes"] == DEFAULTS["max_input_bytes"]
    assert policy["rpm_limit"] == DEFAULTS["rpm_limit"]
    assert policy["max_parallel_requests"] == DEFAULTS["max_parallel_requests"]
    assert policy["budget_duration"] == DEFAULTS["budget_duration"]


def test_other_projects_are_untouched():
    config = apply_project_policy(
        {**BASE, "projects": {**BASE["projects"], "other": dict(BASE["projects"]["payments"], display_name="Other")}},
        "payments",
        {"display_name": "Changed"},
    )
    assert config["projects"]["other"]["display_name"] == "Other"
    assert config["projects"]["payments"]["display_name"] == "Changed"


def test_the_result_still_validates(tmp_path):
    config = apply_project_policy(BASE, "payments", {"display_name": "Payments"})
    path = tmp_path / "projects.toml"
    write_config(path, config)
    assert read_config(path) == config


def test_parallel_requests_must_be_a_sensible_number(tmp_path):
    from bedrock_gateway.config import ConfigError

    path = tmp_path / "projects.toml"
    config = apply_project_policy(BASE, "payments", {})
    config["projects"]["payments"]["max_parallel_requests"] = 0
    with pytest.raises(ConfigError, match="max_parallel_requests"):
        write_config(path, config)
