# Workplace pilot

The wider pilot, after [ACCEPTANCE.md](ACCEPTANCE.md) has passed. These steps need
your real AWS credentials, your workplace permissions and a few days of elapsed
time. None of them have been performed against your workplace account.

1. **Authenticate and discover.** Test `env` mode with terminal access keys (and
   a session token when supplied), then `profile` mode with an existing
   credentials file. Confirm that host discovery and the container use the same
   intended identity, without keys appearing in generated YAML, in `projects.toml`
   or in the tool's `.env`. Configure `eu-west-2`, your project selector and the
   exact approved model IDs. Other-region destinations must be excluded, and
   missing permissions must not approve a profile.
2. **Start and read the logs.** Check `docker compose ps` and
   `docker compose logs gateway`. Confirm the callback loads without an import
   error and PostgreSQL is healthy. Rotate credentials and recreate the gateway;
   verify requests use the new credentials. File profiles resolve on the host;
   source AWS files/caches must not be mounted or made world-readable. Confirm
   the container can read `state/runtime/`, and private state/keys are not in
   that mount. Exercise both clean setup and legacy-key migration.
3. **List and isolate.** Authenticate `/v1/models` with project A's key: only A's
   approved aliases should appear. Repeat with B. Make a `/v1/messages` request
   for B's alias using A's key and expect a denial. Attempt
   `/bedrock/model/.../invoke` with a project key and expect a route denial. The
   master key must be rejected for inference. An approved alias plus a different
   profile in `model_id` must return 403 before invoking anything, with or without
   streaming. Run the offline transport-interception regressions before trying
   these denial checks against AWS.
4. **Smoke test.** One short text request through the existing Anthropic SDK
   style, first non-streaming and then streaming. Check the selected application
   inference profile's CloudWatch metrics and invocation logging if enabled. Do
   not infer success from catalogue visibility alone.
5. **Claude Code.** Select the project, model and code folder, or pass
   `claude --project <id> --cwd <folder>` through the setup wrapper. Confirm it
   starts in that folder. Check `/status`, ask it to explain a tiny sample file,
   then request a harmless edit that exercises a tool call. Confirm `/model`
   discovery shows permitted aliases and check the gateway log for the actual
   model and profile. The launcher's temporary `--settings` connection values must
   override ordinary user/project/local Bedrock settings, without changing those
   files. Confirm `Command line arguments` appears in `/status`. Managed policy
   must still apply; follow the connection/permission checks in ACCEPTANCE.md.
6. **Limits.** Request `max_tokens` above the project cap and expect a denial
   before inference. Submit a system or tool prompt beyond the estimated context
   cap and expect a denial. Set a very small pilot budget and verify LiteLLM
   rejects subsequent requests once it is consumed. Budget verification incurs a
   small amount of real model usage, so choose the amount deliberately. Compare
   gateway spend with AWS usage, including cache costs and failed or interrupted
   streams.
7. **Persistence.** Stop and restart with the menu. Verify that usage, project
   teams and virtual keys remain in PostgreSQL. A lost database connection must
   not admit unverifiable budgeted requests.
8. **Regional failure.** Remove `GetInferenceProfile` permission in an isolated
   test role, or use a controlled test fixture. After the 60-second verification
   cache expires, requests must fail closed. Do not change production inference
   profiles to test this.
9. **Second computer.** Download or extract a clean source ZIP, run Setup and try
   the demo. For local inference, authenticate that computer normally and
   configure the same project. Transfer only deliberately selected client
   credentials through your approved secret-sharing method; never copy `.env`,
   the database volume or the whole `keys/client-keys.json` to another user.
10. **Daily refresh.** The catalogue expires after 24 hours. Run
    `sh setup.sh discover`, `sh setup.sh up` and `sh setup.sh provision` each day
    the gateway is in use, or use the menu's *Refresh profiles* step. Confirm the
    refusal path: an expired catalogue must refuse requests rather than serve a
    stale policy.

Record the actual LiteLLM, Claude Code, model and region versions used, task
outcome, latency, retries and total cost. Compare cost per completed task before
choosing a cheaper default.
