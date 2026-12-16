# Working on InferenceHub

Read [README.md](README.md), [DEVELOPMENT.md](DEVELOPMENT.md) and
[VERIFICATION.md](VERIFICATION.md) before changing behaviour. The development
guide is the living architecture/status/roadmap document. Keep it current.

## Working rules

- Preserve existing uncommitted work. Do not discard, overwrite or silently
  commit unrelated edits. The user handles publishing unless they request it.
- Use LiteLLM for LLM protocol translation and budget accounting. Keep custom
  code focused on project policy, discovery, onboarding and operability.
- The initial deployment is single-region `eu-west-2`. Validate actual profile
  destination ARNs. Never introduce implicit cross-region or premium fallback.
- Model approvals and project identity are enforced on requests, not just in a
  picker. Identity comes from authenticated key/team metadata.
- Reject client backend overrides including `model_id` in normalized arguments
  and the original body. Keep a real Messages route regression before dispatch.
- Claude connection values use private temporary session `--settings`, with
  empty values for legacy provider/auth settings. Preserve normal permission
  sources and managed policy; never use host-routing bypass flags to override it.
- Multiple profiles for the same approved model are ambiguous: refuse them
  until the administrator selects exactly one. Preserve model-based aliases.
- Use `local_state.client_keys_path` for legacy-key migration. Conflicting keys
  require an explicit administrator decision; never pick or regenerate one.
- `state/runtime/` is a sanitized, non-secret container view. Keep credentials,
  keys, prompts and private state outside it. Use the permission-aware atomic
  writers; never solve container access by making AWS credential files public.
- AWS file profiles are resolved on the host. Docker receives only a snapshot
  of the chosen identity, through its environment. Never log/persist the values
  in YAML, source, documentation or fixtures. Fixtures use synthetic keys only.
- Windows permission changes need backup, verification and recovery. A failed
  hardening attempt must not replace working settings with unreadable data.
- Do not run live AWS/model calls merely to validate code. Use the offline
  tests and clearly identify any live acceptance work that remains.

## Validation and documentation

Run relevant tests, then the full suite when the change crosses policy,
credentials or runtime boundaries. Run `python -m ruff check .` and
`python -m mypy`. Use the pinned LiteLLM for provider/SSE integration checks.
Do not claim a Docker/Linux/AWS check passed because a mocked test passed.

When changing behaviour:

1. Update the user instructions and relevant acceptance steps.
2. Update current behaviour, decisions and roadmap status in DEVELOPMENT.md.
3. Record the commands, environment, results and remaining gaps in
   VERIFICATION.md. Mark roadmap items complete only with evidence.
4. Keep DEVELOPMENT.md and this file in the source ZIP and test its allowlist.

See the guide for architecture, implementation locations, known limitations,
release gates and prioritized future work.
