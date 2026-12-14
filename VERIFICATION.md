# Local verification — 14 December 2026

Verified on Windows with Python 3.14 and the actual LiteLLM 1.113.4 Python proxy installed in an isolated workspace environment.

- 50 automated checks passed (49 in the full suite, then the added administrator-role check). They exercise discovery, destination-region checks, exact model approvals, denied discovery permissions, pagination, project credential isolation, input/output checks, route restrictions, provisioning and the portal.
- A real LiteLLM ASGI `/v1/messages` route and Router were exercised using a mocked backend and authentication. The gateway returned the Anthropic response format and the project hook rejected an excessive output request before dispatch. This is a proxy integration check, not a live Bedrock, budget/database or streaming acceptance test.
- The demo portal was opened and visually checked in a browser. It showed the approved profile catalogue, policy values and the excluded cross-region profile with its reason.
- `doctor` correctly reported Git available and Docker, AWS CLI and Claude Code absent on this PC.

The live Docker Compose deployment, database-backed budgets, workplace AWS/SSO permissions, actual Bedrock inference, Claude Code tool loops and macOS/Linux operation remain to be verified using [ACCEPTANCE.md](ACCEPTANCE.md). No work-account credentials, live AWS calls or remote repository publishing were used.

The ZIP packager uses an explicit source-file allowlist and excludes `.env`, `state/`, the real `projects.toml`, `.git`, local environments and Python caches. The repository has no configured remote.
