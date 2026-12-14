from copy import deepcopy

import pytest

from bedrock_gateway.demo import CLAUDE, DemoBedrock, demo_config
from bedrock_gateway.discovery import discover, verify_regional_profile
from bedrock_gateway.render import iam_policy, render_litellm


def test_project_tag_and_region_are_both_required(report):
    project = report["projects"]["example"]
    assert len(project["profiles"]) == 2
    assert len(project["excluded"]) == 1
    assert "eu-west-1" in project["excluded"][0]["reason"]
    assert all(p["region"] == "eu-west-2" for p in project["profiles"])


@pytest.mark.parametrize("mutator", [
    lambda d: d.update(status="INACTIVE"),
    lambda d: d.update(models=[]),
    lambda d: d.update(type="SYSTEM_DEFINED"),
    lambda d: d.update(models=[{"modelArn": "arn:aws:bedrock:us-east-1::foundation-model/anthropic.test"}]),
    lambda d: d.update(models=[{"modelArn": "arn:aws:bedrock:eu-west-2::foundation-model/global.anthropic.test"}]),
    lambda d: d.update(models=[{"modelArn": "not-an-arn"}]),
    lambda d: d.update(models=[{"modelArn": "arn:aws:bedrock:eu-west-2:111122223333:inference-profile/unknown"}]),
])
def test_unverifiable_profiles_are_rejected(mutator):
    detail = deepcopy(next(iter(DemoBedrock().details.values())))
    mutator(detail)
    with pytest.raises(ValueError):
        verify_regional_profile(detail, "eu-west-2")


def test_source_region_does_not_prove_destination_region():
    details = list(DemoBedrock().details.values())
    with pytest.raises(ValueError, match="Destination leaves"):
        verify_regional_profile(details[2], "eu-west-2")


def test_unapproved_models_remain_visible_to_admin_but_not_callable():
    config = demo_config()
    config["projects"]["example"]["approved_model_ids"] = []
    report = discover(config, DemoBedrock())
    assert report["projects"]["example"]["profiles"] == []
    assert any(p.get("base_model") == CLAUDE for p in report["projects"]["example"]["excluded"])
    with pytest.raises(ValueError, match="No approved"):
        render_litellm(report)


def test_explicit_profile_selection_does_not_require_tag_access():
    config, client = demo_config(), DemoBedrock()
    arn = next(iter(client.details))
    config["projects"]["example"]["profile_arns"] = [arn]
    client.list_tags_for_resource = lambda **kwargs: (_ for _ in ()).throw(AssertionError("tags must not be read"))
    report = discover(config, client)
    assert len(report["projects"]["example"]["profiles"]) == 1


def test_tag_permission_error_never_grants_access():
    client = DemoBedrock()
    client.list_tags_for_resource = lambda **kwargs: (_ for _ in ()).throw(PermissionError("denied"))
    report = discover(demo_config(), client)
    assert report["projects"]["example"]["profiles"] == []
    assert len(report["projects"]["example"]["excluded"]) == 4


def test_pagination_is_followed():
    client = DemoBedrock()
    details = list(client.details.values())
    calls = []
    def page(**kwargs):
        calls.append(kwargs)
        return {"inferenceProfileSummaries": details[1:]} if kwargs.get("nextToken") else {"inferenceProfileSummaries": details[:1], "nextToken": "second"}
    client.list_inference_profiles = page
    assert len(discover(demo_config(), client)["projects"]["example"]["profiles"]) == 2
    assert calls[1]["nextToken"] == "second"


def test_render_keeps_profile_billing_identity_and_regional_route(report):
    config = render_litellm(report)
    for entry in config["model_list"]:
        params = entry["litellm_params"]
        assert params["aws_region_name"] == "eu-west-2"
        assert ":application-inference-profile/" in params["model"]
        assert params["base_model"]
        assert entry["model_info"]["base_model"].startswith("bedrock/")
    assert config["router_settings"]["fallbacks"] == []
    assert config["general_settings"]["database_url"] == "os.environ/DATABASE_URL"


def test_demo_cannot_be_used_as_live_config(report):
    report["mode"] = "demo"
    with pytest.raises(ValueError, match="Demo"):
        render_litellm(report)


def test_iam_template_restricts_direct_model_calls_to_profiles(report):
    statements = {s["Sid"]: s for s in iam_policy(report)["Statement"]}
    models = statements["ModelsOnlyViaApprovedProfiles"]
    assert models["Condition"]["ArnEquals"]["bedrock:InferenceProfileArn"]
    assert all(":eu-west-2:" in arn for arn in models["Resource"])
    assert statements["DenyInferenceOutsideApprovedRegion"]["Effect"] == "Deny"
