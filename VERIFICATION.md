# Local verification — 14 December 2026

Verified on Windows with Python 3.14 and the actual LiteLLM 1.113.4 Python proxy installed in an isolated workspace environment.

- The updated full suite passed 63 checks. A subsequent focused authentication run passed 13 checks, including one added selection-retention check (64 distinct checks passed across those runs). Coverage includes discovery, regional checks, project isolation, request limits, provisioning, credential selection and the portal.
- Real Boto3 credential resolution was checked with synthetic terminal keys and temporary named-profile files, including a stale `AWS_PROFILE`, temporary session token and custom file locations. Docker invocation was mocked to verify environment passthrough, read-only mounts and the absence of key values from generated YAML/command arguments. No AWS request was made.
- The launcher was checked with an explicitly selected code folder, and the Linux setup script passed a POSIX-shell syntax check under Git Bash. Linux/Windows CI jobs are prepared; Linux runtime behaviour has not been executed on this Windows host.
- A real LiteLLM ASGI `/v1/messages` route and Router were exercised using a mocked backend and authentication. The gateway returned the Anthropic response format and the project hook rejected an excessive output request before dispatch. This is a proxy integration check, not a live Bedrock, budget/database or streaming acceptance test.
- The demo portal was opened and visually checked in a browser. It showed the approved profile catalogue, policy values and the excluded cross-region profile with its reason.
- `doctor` correctly reported Git available and Docker, AWS CLI and Claude Code absent on this PC.

The live Docker Compose deployment (including actual credential injection/mounts), database-backed budgets, workplace permissions, Bedrock inference, Claude Code tool loops and Linux operation remain to be verified using [ACCEPTANCE.md](ACCEPTANCE.md). No work-account credentials, live AWS calls or remote repository publishing were used.

The ZIP packager uses an explicit source-file allowlist and excludes `.env`, `state/`, the real `projects.toml`, `.git`, local environments and Python caches. The repository has no configured remote.
