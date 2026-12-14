"""Synthetic fixtures for trying the interface without AWS or LLM charges."""
from __future__ import annotations

from .discovery import discover


CLAUDE = "anthropic.claude-3-5-haiku-20241022-v1:0"
NEMOTRON = "nvidia.nemotron-nano-9b-v2"


def demo_config():
    return {
        "region": "eu-west-2", "gateway_url": "http://127.0.0.1:4000",
        "projects": {"example": {
            "display_name": "Example project", "tag_key": "Project", "tag_value": "example",
            "profile_arns": [], "approved_model_ids": [CLAUDE, NEMOTRON],
            "budget_usd": 10.0, "budget_duration": "30d", "max_estimated_input_tokens": 32000,
            "max_output_tokens": 4096, "max_input_bytes": 1000000, "rpm_limit": 20,
        }},
    }


class DemoBedrock:
    def __init__(self):
        self.details, self.tags = {}, {}
        for profile_id, name, model, regions, project in [
            ("demohaiku001", "Haiku development", CLAUDE, ["eu-west-2"], "example"),
            ("demonemo0001", "Nemotron experiment", NEMOTRON, ["eu-west-2"], "example"),
            ("democross001", "Cross-region example", CLAUDE, ["eu-west-2", "eu-west-1"], "example"),
            ("demoother001", "Another project", CLAUDE, ["eu-west-2"], "another-project"),
        ]:
            arn = f"arn:aws:bedrock:eu-west-2:111122223333:application-inference-profile/{profile_id}"
            self.details[arn] = {
                "inferenceProfileArn": arn, "inferenceProfileId": profile_id,
                "inferenceProfileName": name, "type": "APPLICATION", "status": "ACTIVE",
                "models": [{"modelArn": f"arn:aws:bedrock:{region}::foundation-model/{model}"} for region in regions],
            }
            self.tags[arn] = [{"key": "Project", "value": project}]

    def list_inference_profiles(self, **kwargs):
        return {"inferenceProfileSummaries": list(self.details.values())}

    def get_inference_profile(self, inferenceProfileIdentifier):
        return self.details[inferenceProfileIdentifier]

    def list_tags_for_resource(self, resourceARN):
        return {"tags": self.tags[resourceARN]}


def demo_report():
    return discover(demo_config(), DemoBedrock(), mode="demo")
