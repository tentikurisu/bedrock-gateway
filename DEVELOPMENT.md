# InferenceHub — development guide and roadmap

Last updated: **16 December 2026**. This is a living document for people and
agents developing the project. Read it with [AGENTS.md](AGENTS.md), the user
[README](README.md) and the latest [verification record](VERIFICATION.md).

## Where we stand

Current source version: **0.1.3**. InferenceHub is a **local proof of concept**, preparing for a controlled
workplace pilot. It has setup scripts for Linux and Windows, offline tests,
project/profile discovery, policy enforcement, a model catalogue screen and
Claude Code onboarding. It uses a real LiteLLM proxy and PostgreSQL in Docker.

The application has not yet completed the live workplace Docker/Bedrock/Claude
Code acceptance sequence. Local Windows tests and mocked provider tests prove
specific contracts; they do not establish Linux operation, model quality,
actual AWS costs or production readiness. The Linux container smoke job is
configured in CI and must be observed passing after the changes are pushed.

The first version targets one region, `eu-west-2`. Shared AWS hosting is a
planned next stage, not infrastructure currently included in this repository.

## Goal and scope

Let existing Anthropic Messages clients and Claude Code use approved Bedrock
models through a controlled gateway. Reduce adoption work while making project
attribution, model choice, cost and request limits visible and enforceable.

LiteLLM performs request/response translation, routing and native budget
accounting. InferenceHub supplies project configuration, AWS discovery,
destination checks, scoped onboarding and a consistent local workflow. It does
not replace Claude Code's agent loop or make all models behave like Claude.

## Current capability status

| Area | Implemented now | Evidence / boundary |
|---|---|---|
| Setup | `setup.sh`, `Setup.cmd`, project-local Python environment and menu | Host checks; native Linux acceptance pending |
| Authentication | Terminal key pairs or named/default/custom file profiles | Real Boto3 resolution with synthetic credentials; no work-account validation |
| Discovery | Application profiles, exact tags/ARNs, exact model approvals, pagination | Offline tests with AWS-shaped responses |
| Regional policy | Every destination must be the configured region; recheck every 60 seconds | Tested with stubs; IAM/SCPs remain the external boundary |
| Profile ambiguity | Refuse all matches for a model when more than one profile is eligible | Ordering-reversal regression test |
| Client compatibility | Anthropic `/v1/messages`, Claude launcher, model discovery, text/tools | Real LiteLLM proxy and SSE tests; live Claude Code still pending |
| Claude connection settings | Private temporary `--settings` file overrides ordinary routing preferences; managed policy retains precedence | Launcher lifecycle tests and official precedence docs; actual CLI acceptance pending |
| Budgets | Native key and shared-team budgets in PostgreSQL | Config/provisioning checked; real database enforcement/billing not yet proven |
| Request caps | Estimated input tokens, output parameter, input bytes, RPM/parallelism | Request-policy tests; input count is an estimate |
| Model catalogue | Read-only local screen scoped by a project key | API and browser checks |
| Admin controls | File-based project policy plus native LiteLLM UI | No custom policy editor or SSO workflow |
| Upgrade safety | Preserve/reuse legacy keys, stop on conflicts, recover failed Windows ACL changes | Migration and native Windows/regression tests |
| Packaging | Source ZIP allowlist; no local settings, credentials or state | Package tests |
| Decision audit | `audit.py` has formatting/parsing helpers | Not wired into request hooks or an archive command yet |
| Shared AWS deployment | Architecture direction documented | No deployable ECS/RDS/IaC stack yet |

## Request and control flows

```mermaid
flowchart LR
    C[Claude Code / Anthropic SDK] --> G[LiteLLM Messages endpoint]
    G --> K[Key/team auth and native budgets]
    K --> H[InferenceHub project/request/profile checks]
    H --> B[Bedrock Converse via application profile ARN]
    G --> P[(PostgreSQL)]
    A[Host setup, AWS discovery and admin configuration] --> R[Sanitized runtime view]
    R --> G
    U[Local catalogue screen] --> G
```

1. Setup reads `projects.toml` and selects AWS credentials on the host.
2. Discovery lists profiles in the configured region, matches the project
   selector, validates ACTIVE application profiles and all destination ARNs,
   and requires exact backing-model approval.
3. Each project/model gets a stable model-based alias. If several profiles
   qualify for the same model, all are excluded until the selector is narrowed.
4. `up` validates the snapshot/policy, migrates legacy client keys, and creates
   the non-secret `state/runtime/` view before starting Docker. The AWS auth
   overlay contains names of environment variables, never their secret values.
5. Both auth methods supply a credential snapshot to the container. File
   profiles are resolved on the host with Boto3; no AWS files/caches are mounted.
6. Provisioning creates or updates a LiteLLM team and restricted key for each
   project. Saved credentials are reused rather than regenerated on upgrade.
7. The launcher supplies gateway URL/key, alias and explicit empty provider/auth
   overrides in both the process environment and a private temporary `--settings`
   JSON file. The file also sets the starting model and clears an ordinary
   `apiKeyHelper`. It can start in a selected code repository. Ordinary Claude
   settings remain loaded; managed policy retains precedence. The temporary file
   is removed after the foreground process exits or launching fails.
8. LiteLLM authenticates and meters requests. The hook checks project/team
   membership, approved alias, forbidden routing overrides (including `model_id`),
   request caps and current regional profile identity before provider dispatch.
   Both normalized arguments and the original client body are checked. The
   gateway translates the response/SSE format.

The catalogue screen is a separate loopback service. It reads authorized model
and key information; it does not relay prompts or receive the master key.

## Source map

| Location | Responsibility |
|---|---|
| `bootstrap.py`, setup wrappers | Install locally and open CLI/menu |
| `bedrock_gateway/cli.py`, `onboarding.py` | Commands, wizard, lifecycle |
| `aws_auth.py` | Identity selection, host resolution, Docker credential snapshot |
| `discovery.py` | Region/profile/approval checks and stable aliases |
| `config.py` | Configuration validation, atomic writers, Windows ACL recovery |
| `local_state.py` | Legacy credential migration and sanitized container view |
| `render.py` | LiteLLM config and IAM policy template |
| `admin.py` | Native LiteLLM team/key provisioning and Claude launcher |
| `admission.py`, `gateway_hook.py` | Request policy and periodic AWS revalidation |
| `portal.py`, `static/index.html` | Read-only project catalogue |
| `preflight.py` | Offline tokenizer/pricing/routing checks with pinned LiteLLM |
| `audit.py` | Unwired decision-audit helpers; see roadmap |
| `compose.yaml` | Local gateway and persistent database |
| `scripts/container_smoke.py` | No-AWS non-root container import/read check |
| `scripts/package.py` | Source ZIP allowlist |

## Local files and permissions

| Path | Contents / handling |
|---|---|
| `projects.toml` | Local admin policy, selectors and limits; Git/ZIP excluded |
| `.env` | Gateway/admin/database secrets and non-secret auth selection; excluded |
| `keys/client-keys.json` | Private client keys; excluded; POSIX owner-only |
| `state/catalog.json` | Full host-side discovery snapshot; private |
| `state/litellm.yaml`, `state/iam-policy.json` | Host-generated configuration; private |
| `state/compose.aws.yaml` | Host-only overlay: variable names, no AWS secret values |
| `state/runtime/catalog.json` | Sanitized routing/policy copy; POSIX `0644` |
| `state/runtime/litellm.yaml` | Generated proxy config using environment references; `0644` |
| `state/runtime/` | Only state directory mounted into the gateway; POSIX `0755`, read-only mount |
| OS temp `inferencehub-claude-*/settings.json` | Session gateway connection/key only; private atomic write, removed on exit/error; never packaged |

Host state/client keys and the auth overlay are outside the mounted runtime
view. The public view contains only approved model/profile metadata and policy
fields; arbitrary local configuration fields and discovery errors are omitted.
It contains no prompts, AWS keys or client credentials.

On Windows, private writes are prepared in a temporary file. ACLs are backed up,
changed for the executing account SID and verified. Failed hardening restores
the earlier ACL; the original settings are replaced only after a usable candidate
is ready. The executing SID receives read, write and delete access so atomic
replacement and temporary-key cleanup work even without parent delete-child
permission. A fallback warning means folder permissions should be checked; it does
not claim that a restricted token achieved an owner-only ACL. The native
backup/restore behaviour follows Microsoft's
[icacls documentation](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/icacls).

Legacy `state/client-keys.json` migrates to `keys/` before startup, provisioning
or launch. Identical records merge; conflicting keys stop the operation. The
legacy file is removed only after the private destination is verified. The
gateway mounts neither path, even during an interrupted upgrade.

Docker receives AWS credentials through its environment. Docker administrators
can inspect container configuration: app-file exclusion is not a secret vault.
For temporary/file-based credentials, refresh on the host and recreate the
gateway when credentials expire. Automatic renewal inside the container is not
implemented. A future shared AWS service should use a task IAM role instead.

## Decisions to preserve

- Single region is explicit. An `eu.`/`global.` prefix is not a residency check.
- Approved application profile ARNs reach Bedrock through Converse. The pinned
  LiteLLM contract tests cover why Invoke cannot identify opaque profile IDs.
- Alias stability is per project/model. Ambiguity must not silently select a
  different billing profile based on API enumeration order.
- An approved alias never authorizes a client-supplied backend `model_id`. Reject
  it before dispatch and retain a real `/v1/messages` regression test, including
  streaming, against the pinned provider with an intercepted HTTP transport.
- Claude connection settings belong in session `--settings` as well as the
  process environment: ordinary settings can replace inherited environment
  values. Explicit empty strings cancel legacy provider flags/auth headers.
  Reserve `--settings` in launcher extras to avoid replacing that file. Do not
  exclude normal settings sources or set provider-host bypass flags. Managed
  organisation policy remains authoritative; validate it with the work CLI.
- Budgets use native LiteLLM accounting and PostgreSQL. Do not add a competing
  dollar counter. Unknown pricing stays blocked; profile routes retain base-model
  metadata for capability/pricing lookup.
- Input counts are estimates. Never label them exact provider token counts or
  promise that a gateway budget exactly caps the AWS invoice.
- No hidden premium/cross-model fallback. Escalation needs an explicit policy.
- File-based AWS profiles resolve on the host. No `chmod 644` advice for source
  credential files, and no mount of the user's full AWS directory.
- Keep Anthropic compatibility in LiteLLM; custom work belongs at the policy and
  onboarding boundaries. Native Bedrock SDK compatibility is a separate project.

## Development and validation

Use Python 3.11+ and a project-local environment. Install the optional test tools
and the pinned proxy when working on provider behaviour:

```sh
python -m pip install -e ".[test]" "litellm[proxy]==1.113.4"
python -m pytest -q
python -m ruff check .
python -m mypy
python scripts/package.py
```

Use `.venv/bin/python` on Linux or `.venv\Scripts\python.exe` on Windows if the
environment is not activated. Tests use synthetic credentials and mocked AWS
responses. The real LiteLLM tests cover routing, formatting, SSE and hooks; auth,
database budgets and provider inference are not established by those mocks.

The Linux container smoke job runs the pinned image as its default non-root
user, imports the hook and reads the runtime view prepared under a restrictive
host umask. It uses no AWS credentials and sends no inference request. The full
Linux/Windows CI matrix and live [acceptance](ACCEPTANCE.md) remain separate gates.

When upgrading LiteLLM, validate application-profile routing, base-model pricing,
SSE/tool behaviour, key routes, callback loading and the image UID/Python contract.
Do not update a version pin based on catalogue visibility alone.

## Known operational limits

- The snapshot expires after 24 hours. Refresh discovery, recreate the gateway
  and provision. The menu exposes refresh; no scheduler does this automatically.
- Profile verification is cached for 60 seconds. IAM/SCPs must enforce the
  organisation's regional boundary independently.
- The POC handles text/tools. Images/documents/audio/video are explicitly refused.
- Model quality, optional-parameter loss, thinking/caching, context behaviour and
  actual cost per completed task need a model-specific live evaluation.
- Preflight is currently manual and needs LiteLLM installed locally or a running
  container. It is not automatically a successful-start gate yet.
- The portal has no policy editor and requires a pasted project key. UI writes
  need a deliberate authentication/authorization design.
- Source bind mounts are convenient for a pilot. A shared service should use a
  built image, durable database, managed secrets and controlled rollout.
- Actual Claude Code settings merging and managed policy have not been exercised
  here; launcher tests inspect its arguments/file lifetime, not a real CLI.
  Managed provider/endpoint restrictions can require administrator approval for
  the gateway. A forced termination of the launcher/OS may leave its private temp
  file; automatic stale-secret cleanup and detached-session support remain open.

## Prioritized roadmap

Keep entries small enough to verify. Move items to done with evidence, not just
because a function exists. Use a dated note for completed milestones.

### P0 — prove the workplace pilot

- [ ] Observe the Linux Docker smoke CI job passing on this commit.
- [ ] Complete ACCEPTANCE.md on the actual Linux work computer, in both auth modes.
- [ ] Verify real key/team isolation, PostgreSQL persistence and fail-closed
  budget behaviour; exercise database outage/restart paths.
- [ ] Verify exact profile attribution and all runtime requests remain in
  `eu-west-2` under the workplace IAM/SCP policy.
- [ ] Test Claude Code read/edit/tool loops and streaming with a regional Claude
  baseline where available and the exact approved alternative model.
- [ ] Validate session routing with existing user/project Bedrock settings, and
  confirm managed connection and permission restrictions still take precedence.
- [ ] Record costs, retries, latency and task success, then reconcile AWS usage.
- [ ] Run the longer PILOT.md checks, including expiry and credential rotation.

### P1 — improve daily usability and predictability

- [ ] Improve release/setup diagnostics and corporate package-mirror support;
  evaluate a packaged launcher for machines without a ready Python environment.
- [ ] Run preflight automatically before allowing gateway startup, including a
  clean-container path that does not require host LiteLLM installation.
- [ ] One guided refresh/restart/provision action with clear error recovery.
- [ ] Scheduled catalogue refresh with controlled config rollout, expiry warnings
  and explicit handling of revoked/changed profiles.
- [ ] Improve key onboarding so a new developer does not paste a key manually;
  keep project scope and avoid distributing administrator credentials.
- [ ] Define temporary connection-key cleanup after forced launcher termination,
  and settings/key lifetimes for detached or background Claude sessions.
- [ ] Add clearer model capability/context information and model-specific token
  counting where the provider supports it. Preserve safe estimate fallbacks.
- [ ] Decide how alternative models should handle Claude-only parameters, with a
  compatibility table and visible limitations rather than silent assumptions.

### P2 — administration and observability

- [ ] Wire `audit.py` into real allow/refuse hook paths; add archive/rotation,
  retention controls and tests proving prompts/keys never enter decision logs.
- [ ] Add an authenticated policy editor with validation, history and rollout
  status; distinguish project administrators from gateway administrators.
- [ ] Add budget/expiry/health notifications and per-project cost dashboards.
- [ ] Add per-developer credentials within shared project budgets; evaluate the
  LiteLLM edition/features needed for organisational SSO.
- [ ] Add versioned policy/catalogue schemas and tested upgrade/rollback tooling.

### P3 — persistent AWS service and broader integrations

- [ ] Build an immutable gateway image and ECS/Fargate deployment in `eu-west-2`.
- [ ] Add RDS PostgreSQL, task IAM roles, Secrets Manager, internal TLS and
  organisational authentication; keep task IAM policies tightly scoped.
- [ ] Add shared Redis and concurrency/outage tests before multiple replicas.
- [ ] Provide deployment/backup/recovery/upgrade runbooks and infrastructure code.
- [ ] Evaluate a Bedrock-compatible entry point for existing native SDK callers.
- [ ] Evaluate other providers only with explicit residency/credential policies;
  never broaden the default AWS-only path by accident.

### Completed — 16 December 2026 routing repair

- [x] Reject `model_id` in normalized/original requests. Reproduced the bypass on
  0.1.2 through the real Messages endpoint with Bedrock HTTP intercepted, then
  verified 403 and no provider dispatch for normal/streaming requests after repair.
- [x] Supply private session `--settings` for Claude connection values; clear
  ordinary legacy provider/auth values without editing persistent settings.
- [x] Verify temporary settings cleanup after success, child error, interruption
  and write failure; grant the executing Windows SID delete access for cleanup.
- [x] Document managed-policy precedence and add explicit workplace checks.

### Completed — earlier repair pass

- [x] Separate private host state from the container-readable runtime catalogue.
- [x] Recover failed Windows ACL hardening without replacing working settings.
- [x] Resolve file credentials on the host; remove credential permission-widening
  advice and AWS source/cache mounts.
- [x] Migrate legacy client keys, retain existing values and stop on conflicts.
- [x] Refuse ambiguous same-model profile selection independent of result order.
- [x] Correct the budget acceptance procedure and repair the lint failure.
- [x] Add this guide, AGENTS.md and their packaging checks.

## Keeping this document alive

Every behaviour change should update the relevant architecture/decision/limit
section, user README and acceptance steps. Record actual commands/results in
VERIFICATION.md and adjust roadmap checkboxes only when their evidence exists.
If a plan changes, write the current decision and reason here rather than leaving
contradictory promises in older sections. Do not put credentials, private profile
ARNs, account details or prompt contents into development notes.
