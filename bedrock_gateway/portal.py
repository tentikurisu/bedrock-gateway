from __future__ import annotations

from pathlib import Path
import os

import httpx
from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.responses import HTMLResponse


def create_app(report: dict, gateway_url="http://127.0.0.1:4000", transport=None):
    app = FastAPI(title="Bedrock Project Gateway", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        return response

    @app.get("/", response_class=HTMLResponse)
    async def home():
        return Path(__file__).with_name("static").joinpath("index.html").read_text(encoding="utf-8")

    @app.get("/api/status")
    async def status():
        return {"mode": report["mode"], "region": report["region"], "gateway_url": gateway_url, "launcher": ".\\Setup.cmd" if os.name == "nt" else "sh setup.sh"}

    @app.get("/api/catalog")
    async def catalog(authorization: str | None = Header(default=None)):
        spend = None
        if report["mode"] == "demo":
            projects = list(report["projects"].values())
        else:
            if not authorization or not authorization.startswith("Bearer "):
                raise HTTPException(401, "Enter your project gateway key")
            try:
                async with httpx.AsyncClient(base_url=gateway_url, timeout=15, transport=transport) as client:
                    headers = {"Authorization": authorization}
                    models_response = await client.get("/v1/models", headers=headers)
                    info_response = await client.get("/key/info", headers=headers)
                    if models_response.status_code in (401, 403) or info_response.status_code in (401, 403):
                        raise HTTPException(401, "Project key was not accepted")
                    models_response.raise_for_status()
                    info_response.raise_for_status()
                    allowed = {item["id"] for item in models_response.json()["data"]}
                    info = info_response.json()["info"]
                    project_id = (info.get("metadata") or {}).get("gateway_project")
                    if project_id not in report["projects"]:
                        raise HTTPException(403, "This is not a project gateway credential")
                    project = report["projects"][project_id]
                    projects = [{**project, "profiles": [p for p in project["profiles"] if p["alias"] in allowed], "excluded": []}]
                    spend = {"spend": info.get("spend"), "max_budget": info.get("max_budget"), "budget_reset_at": info.get("budget_reset_at")}
            except httpx.HTTPError as error:
                raise HTTPException(503, "Gateway unavailable. Start Docker Compose and provision your project key.") from error
        return {"mode": report["mode"], "region": report["region"], "discovered_at": report["discovered_at"], "projects": projects, "credential_budget": spend}

    return app
