"""The approved models must be usable before the gateway is started."""
from __future__ import annotations

import pytest

from bedrock_gateway.preflight import audit, format_report, pricing_gate, route_for

pytest.importorskip("litellm")


def test_application_inference_profiles_use_the_converse_route():
    """An opaque profile id names no provider, so the invoke route cannot work."""
    assert route_for("arn:aws:bedrock:eu-west-2:111122223333:application-inference-profile/abc") == "converse"
    assert route_for("arn:aws:bedrock:eu-west-2::foundation-model/anthropic.claude-3-5-haiku-20241022-v1:0") == "invoke"


def test_approved_models_can_be_tokenised_and_priced(report):
    results = audit(report)
    assert results
    for item in results:
        assert item["usable"], item
        assert item["route"] == "converse"


def test_litellm_can_price_every_alias_so_requests_are_not_refused(report):
    """block_requests_for_models_without_pricing would refuse an unpriced alias."""
    gates = pricing_gate(report)
    assert gates
    for item in gates:
        assert item["callable"], item
        # Pricing is only found through the deployment's base_model.
        assert item["base_model"].startswith("bedrock/")


def test_report_names_the_problem_when_a_model_is_unusable(report, monkeypatch):
    import litellm

    def broken_counter(model=None, text=None):
        raise RuntimeError("no tokenizer for this model")

    monkeypatch.setattr(litellm, "token_counter", broken_counter)
    results = audit(report)
    assert results
    for item in results:
        assert not item["usable"]
        assert any("no tokenizer" in problem for problem in item["problems"])
    text = format_report(results, [])
    assert "NOT USABLE" in text
    assert "no tokenizer" in text
