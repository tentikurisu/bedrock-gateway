# Local verification — 16 December 2026

Source version **0.1.3**, verified on Windows with Python 3.11.9 and the pinned LiteLLM 1.113.4 proxy installed
in the project environment (`.venv`). No AWS request, no Docker container and no
model call was made.

## The suite

**112 passed, 1 skipped**, with 40 dependency warnings. The skipped check validates
POSIX runtime permissions and is enabled in the Linux CI matrix. Tests run
against the same LiteLLM release the configured container
image runs, so the routing and policy behaviour is checked against the real
library rather than a stand-in.

- Discovery, regional destination checks, project isolation, request limits,
  provisioning, credential selection, the project screen and the packager.
- The real LiteLLM proxy: the Anthropic `/v1/messages` route, the virtual key
  route allowlist, the administrator-key refusal and the hook's own denial path.
- `tests/test_bedrock_routing.py` pins the contract with LiteLLM: an application
  inference profile ARN is **refused** by the invoke route, and the converse route
  sends the whole ARN to Bedrock with the configured region.
- `tests/test_litellm_integration.py` proves the streaming path: the proxy emits
  Anthropic SSE (`message_start`, `content_block_delta`) and a policy breach is
  refused **before** any token is streamed.
- The same file now tests an approved alias with an unapproved profile in
  `model_id` through the actual `/v1/messages` ASGI route, both streaming and
  non-streaming. A control request reaches the real Bedrock adapter with the
  approved full ARN; its HTTP transport deliberately raises before network I/O.
  The override returns 403 and never reaches that transport. These two tests
  failed against the unpatched 0.1.2 admission policy, reproducing dispatch, then
  passed with the repair. Auth/database and AWS profile responses remain mocked.
- `tests/test_admission.py` checks forbidden overrides in both normalized
  arguments and the original body, now including `model_id`.
- `tests/test_claude_launcher.py` inspects the actual temporary settings during
  the mocked child call: gateway URL/key, selected alias, explicit empty legacy
  provider/auth values, no AWS keys in JSON, preserved normal settings files,
  reserved `--settings` and chosen working directory. It checks cleanup after
  success, nonzero exit, `OSError`, `KeyboardInterrupt` and settings-write failure.
  The private writer and Windows ACL operations run on the host; Claude itself
  is not installed or invoked.
- `tests/test_preflight.py` proves every approved model can be tokenised and
  priced, and that LiteLLM's own pricing gate would not refuse the alias.
- `tests/test_boot_without_tomllib.py` checks hook import with `tomllib` blocked.
  It does not establish support for Python older than the declared 3.11 minimum.
- `tests/test_onboarding_policy.py` proves re-running the wizard cannot reset
  limits or the profile selector that was set by hand.
- `tests/test_package.py` proves the download carries no local state or secrets.
- `tests/test_local_state.py` covers key migration/reuse, conflict refusal,
  sanitized runtime copies, ACL rollback and preservation of existing settings
  on write failure. The CLI startup test checks migration/runtime preparation
  happens before Docker starts.
- The duplicate-profile regression reverses AWS enumeration order and verifies
  that all ambiguous routes stay excluded until exactly one ARN is selected.
- Real Boto3 tests resolve synthetic terminal/file credentials, including an
  owner-only file. Source files and SSO caches are no longer passed into Docker.

Commands executed from the project with `.venv` selected:

```text
python -m pytest -q --disable-warnings  -> 112 passed, 1 skipped
python -m ruff check .                 -> All checks passed
python -m mypy                         -> Success, 16 source files
git diff --check                       -> clean
```

`PYTHONDONTWRITEBYTECODE=1` and `LITELLM_LOCAL_MODEL_COST_MAP=true` were set;
checker caches were directed to the task's scratch directory. Tests used only
synthetic credentials. Windows temporary-file tests exposed missing delete
permission on the hardened file. The executing SID now gets read/write/delete;
private atomic writes and cleanup pass in the OS temp directory. ACL rollback
remains covered with an injected access failure.

## What was found and fixed

- **Client `model_id` could bypass the selected profile.** It is now rejected
  before provider dispatch, independently of IAM, in the original request and
  normalized proxy arguments. Real Messages route regressions cover both modes.
- **Inherited environment alone did not pin Claude's connection.** The launcher
  now writes private session `--settings` connection values, including empty
  provider/auth overrides, and removes the file after the child finishes or
  launching fails. Persistent Claude settings and normal permission sources are
  retained. Managed policy retains precedence; no host-routing bypass flag or
  settings-source exclusion is introduced.
- **The invoke route could never have worked.** LiteLLM 1.113.4 cannot resolve a
  provider from an application inference profile ARN, because the profile id names
  no provider, and it refuses that route with a message pointing at the converse
  route. Every approved profile now uses the converse route. The behaviour is
  pinned by a test.
- Existing `state/client-keys.json` records migrate to the private `keys/` store
  before startup/provisioning/launch, and are reused. Conflicting stores stop the
  operation rather than silently choosing/regenerating credentials.
- Only `state/runtime/` is mounted. Its sanitized catalogue/config use explicit
  POSIX read permissions for the non-root gateway; host state stays private.
- File-profile authentication resolves on the host and supplies only the selected
  credential snapshot through Docker's environment. No AWS file/cache mounts or
  credential permission-widening advice remains.
- Same-model profile ambiguity is refused, independent of API enumeration order.
- Re-running the project wizard no longer resets limits, and no longer switches an
  explicitly ARN-pinned project to tag selection without being asked.
- `max_parallel_requests` is now a project setting instead of a constant.
- The project screen and the menu gained the daily refresh and the preflight step
  that the workflow already required.
- Private writes are atomic. Windows uses the executing SID with ACL backup,
  verification and recovery; failed hardening restores prior permissions or
  stops without replacing the existing settings. POSIX private files stay `0600`.
- The budget acceptance procedure now checks refusal below already recorded spend
  and requires restoration. Project-policy edits require rediscovery before up.
- DEVELOPMENT.md and AGENTS.md provide living architecture/roadmap guidance and
  are included in the ZIP. The audit import-order lint error was corrected.

## The container image, checked without Docker

The earlier manifest inspection recorded these properties for
`ghcr.io/berriai/litellm:v1.113.4` (not re-inspected or executed in this repair pass):

- **Python 3.13**, so `tomllib` and `datetime.UTC` are both available.
- **Runs as uid 65532:65532**, and the entrypoint is `/app/docker-entrypoint.sh`.
- **`HOME=/app`**, not `/root`.

The implementation now avoids AWS file/cache mounts entirely. The independent
non-root runtime-read issue is addressed by the sanitized runtime directory.
The new `container-smoke` CI job prepares that directory under a restrictive
umask, runs the pinned image as its default UID and checks hook import plus
catalogue/config readability. This job is configured but has not run locally:
Docker is unavailable on this PC. Observe its result after pushing.

## Still to be verified in the workplace environment

The live Docker Compose deployment, real credential injection, database-backed
budgets, workplace IAM permissions, Bedrock inference, the Claude Code tool loop
and Linux operation. [ACCEPTANCE.md](ACCEPTANCE.md) is the short go/no-go for
this; [PILOT.md](PILOT.md) is the wider pilot. None of it has been performed
against a real account.

Specifically, run the Claude Code connection checks with existing user/project
Bedrock settings and with applicable managed connection/permission policy.
Official [settings precedence](https://code.claude.com/docs/en/settings#settings-precedence)
and [empty environment overrides](https://code.claude.com/docs/en/env-vars#precedence)
were checked for this implementation. Launcher tests verify our file/arguments
and cleanup, not Claude's actual settings merge or your organisation's policy.
The live CLI version and results must be recorded in ACCEPTANCE.md/PILOT.md.

## Static checks

`ruff check .` and `mypy` pass. The CI workflow runs the suite on Linux and
Windows against Python 3.11 and 3.12, repeats the suite with the pinned LiteLLM
installed on both versions, runs the linter/type checker and gates packaging on
the Linux non-root container smoke check. Configuring these jobs is not evidence
that this revision has already passed remote CI.
