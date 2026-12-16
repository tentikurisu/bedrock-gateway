"""A client keeps working when a project is pointed at a new profile."""
from __future__ import annotations

from bedrock_gateway.demo import CLAUDE, DemoBedrock, demo_config
from bedrock_gateway.discovery import alias_for, discover


def renamed_client(client: DemoBedrock, old_id: str, new_id: str) -> DemoBedrock:
    """The same profiles and models behind a different profile id."""
    renamed = DemoBedrock()
    for arn, detail in list(renamed.details.items()):
        if old_id in arn:
            moved = arn.replace(old_id, new_id)
            renamed.details.pop(arn)
            detail = dict(detail)
            detail["inferenceProfileArn"] = moved
            detail["inferenceProfileId"] = new_id
            renamed.details[moved] = detail
            renamed.tags[moved] = renamed.tags.pop(arn)
    return renamed


def test_alias_depends_on_the_model_not_the_profile():
    assert alias_for("payments", CLAUDE) == alias_for("payments", CLAUDE)
    assert alias_for("payments", CLAUDE).startswith("payments--anthropic-claude-3-5-haiku")
    assert alias_for("payments", "nvidia.nemotron-nano-9b-v2") != alias_for("payments", CLAUDE)
    assert alias_for("other", CLAUDE) != alias_for("payments", CLAUDE)


def test_pointing_a_project_at_a_new_profile_keeps_the_alias():
    before = discover(demo_config(), DemoBedrock())["projects"]["example"]["profiles"][0]
    after = discover(demo_config(), renamed_client(DemoBedrock(), "demohaiku001", "demohaiku002"))["projects"]["example"]["profiles"][0]
    assert after["profile_arn"] != before["profile_arn"]
    assert after["alias"] == before["alias"]


def test_duplicate_profiles_for_a_model_are_all_refused_until_explicitly_selected():
    client = DemoBedrock()
    arn = "arn:aws:bedrock:eu-west-2:111122223333:application-inference-profile/demoduplicate"
    client.details[arn] = {
        "inferenceProfileArn": arn, "inferenceProfileId": "demoduplicate",
        "inferenceProfileName": "Haiku development (second profile)", "type": "APPLICATION", "status": "ACTIVE",
        "models": [{"modelArn": f"arn:aws:bedrock:eu-west-2::foundation-model/{CLAUDE}"}],
    }
    client.tags[arn] = [{"key": "Project", "value": "example"}]

    project = discover(demo_config(), client)["projects"]["example"]
    assert len(project["profiles"]) == 1
    assert all(profile["base_model"] != CLAUDE for profile in project["profiles"])
    aliases = [profile["alias"] for profile in project["profiles"]]
    assert len(set(aliases)) == len(aliases)
    ambiguous = [item for item in project["excluded"] if "Ambiguous" in item["reason"]]
    assert len(ambiguous) == 2
    client.details = dict(reversed(list(client.details.items())))
    reversed_project = discover(demo_config(), client)["projects"]["example"]
    assert project["profiles"] == reversed_project["profiles"]
    assert ambiguous == [item for item in reversed_project["excluded"] if "Ambiguous" in item["reason"]]
    config = demo_config()
    config["projects"]["example"]["profile_arns"] = [arn]
    chosen = discover(config, client)["projects"]["example"]["profiles"]
    assert len(chosen) == 1
    assert chosen[0]["profile_arn"] == arn
