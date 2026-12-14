"""Loaded by the real LiteLLM proxy; never implements LLM protocol translation."""
from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

import boto3
import litellm
from fastapi import HTTPException
from litellm.integrations.custom_logger import CustomLogger

from bedrock_gateway.admission import PolicyDenied, check_catalog_fresh, check_request
from bedrock_gateway.config import read_json
from bedrock_gateway.discovery import verify_regional_profile


class ProjectPolicyHook(CustomLogger):
    def __init__(self, report=None, bedrock_client=None, counter=None):
        super().__init__()
        self.report = report
        self.bedrock_client = bedrock_client
        self.counter = counter or litellm.token_counter
        self.checked = {}

    def catalog(self):
        if self.report is None:
            self.report = read_json(Path(os.environ.get("GATEWAY_CATALOG", "/app/state/catalog.json")))
        return self.report

    async def async_filter_listed_models(self, user_api_key_dict, model_names):
        report = self.catalog()
        # A master key can inspect the whole catalogue in the admin UI. Its use
        # for inference is still rejected below because it has no project identity.
        metadata = user_api_key_dict.metadata or {}
        project_id = metadata.get("gateway_project")
        if not project_id:
            role = getattr(user_api_key_dict.user_role, "value", user_api_key_dict.user_role)
            return model_names if role == "proxy_admin" else []
        project = report["projects"].get(project_id, {})
        allowed = {p["alias"] for p in project.get("profiles", [])}
        return [name for name in model_names if name in allowed]

    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        try:
            report = self.catalog()
            check_catalog_fresh(report)
            project_id = (user_api_key_dict.metadata or {}).get("gateway_project")
            project, profile = check_request(report, project_id, data, self.counter)
            if user_api_key_dict.team_id != f"bgw-{project['id']}":
                raise PolicyDenied("Credential must belong to its project team", 403)
            arn = profile["profile_arn"]
            now = time.monotonic()
            if now - self.checked.get(arn, float("-inf")) >= report.get("profile_recheck_seconds", 60):
                if self.bedrock_client is None:
                    self.bedrock_client = boto3.client("bedrock", region_name=report["region"])
                detail = await asyncio.to_thread(self.bedrock_client.get_inference_profile, inferenceProfileIdentifier=arn)
                if detail.get("inferenceProfileArn") != arn:
                    raise PolicyDenied("Profile identity changed", 503)
                base_model, destinations = verify_regional_profile(detail, report["region"])
                if base_model != profile["base_model"] or destinations != profile["model_arns"]:
                    raise PolicyDenied("Profile destinations changed. Rediscover and restart.", 503)
                self.checked[arn] = now
            return data
        except PolicyDenied as error:
            raise HTTPException(status_code=error.status, detail=str(error)) from error
        except Exception as error:
            # Never infer when region/profile verification is unavailable.
            raise HTTPException(status_code=503, detail="Unable to verify the approved regional profile") from error


policy_hook = ProjectPolicyHook()
