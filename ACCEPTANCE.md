# Acceptance — minimal go/no-go

These steps need your real AWS credentials and approved local tooling. They are the
smallest practical set that proves the gateway works. Choose a small pilot budget
and short requests; actual cost depends on the approved model. These steps have
not been performed against your workplace account.

Run them in order and stop at the first failure.

## 0. Offline, no AWS

```sh
sh setup.sh doctor         # Windows: .\Setup.cmd doctor
```

Complete the README's authentication/project configuration first. The demo alone
does not create a live discovery catalogue. Preflight runs after discovery below.

`preflight` needs LiteLLM, which the host tool does not install. Either install
it locally (`python -m pip install "litellm[proxy]==1.113.4"`) or run the check
inside the running gateway:

```sh
docker compose exec gateway python -m bedrock_gateway.preflight --catalog /app/state/catalog.json
```

## 1. Discover

```sh
sh setup.sh discover
sh setup.sh preflight
```

At least one profile must be approved. Check the alias, the base model and the
ARN against your own project records. Other-region destinations must be excluded.
Every approved model must report `OK` in preflight. Resolve ambiguous same-model
profiles by selecting one exact application profile ARN. If running preflight
inside Docker, repeat it after startup and before any inference request.

## 2. Start

```sh
sh setup.sh up
docker compose ps
docker compose logs gateway | grep -i -E "callback|error|traceback"
```

The database must be healthy and the callback must load without an import error.
`state/compose.aws.yaml` must contain variable names and mount paths, never AWS
key values.

Once the gateway is ready, provision the project keys (the menu's start action
does this automatically):

```sh
sh setup.sh provision
```

Use a test environment with the Anthropic SDK installed for the client example
below. The gateway setup itself does not require that client SDK.

Confirm the non-root container can read its sanitized runtime view:

```sh
docker compose exec gateway python -c "import json; print(json.load(open('/app/state/catalog.json'))['region'])"
```

Expect `eu-west-2`. `state/runtime/` is the only state mount. Client keys and
the host auth overlay must not appear there. Both terminal and file-profile
authentication use a selected credential snapshot resolved on the host; source
AWS files/caches are not mounted. Keep credential files private. Recreate the
gateway after renewing credentials and test that the new snapshot works.

## 3. One request, non-streaming

```python
import os
from anthropic import Anthropic

client = Anthropic(base_url="http://127.0.0.1:4000", api_key=os.environ["PROJECT_GATEWAY_KEY"])
response = client.messages.create(
    model=os.environ["PROJECT_MODEL_ALIAS"],
    max_tokens=16,
    messages=[{"role": "user", "content": "Reply with the word ok."}],
)
print(response.content[0].text)
```

Expect a normal Anthropic message. Then the same request with `"stream": True`
must produce `text/event-stream` events beginning with `message_start`.

## 4. Four denials, before inference

First run the offline `test_messages_model_id_override_is_denied_before_bedrock_dispatch`
regression in `tests/test_litellm_integration.py` with the pinned LiteLLM installed.
It intercepts provider HTTP and uses synthetic credentials; it must pass before
testing denials with real credentials.

| Attempt | Expected |
|---|---|
| Project A's key with project B's alias | 403 |
| Project key to `/bedrock/model/<model>/invoke` | 403 |
| Master key to `/v1/messages` | 403 |
| Approved alias plus another profile in body `model_id` (also with `stream: true`) | 403 |

None of these may invoke a model. Check the gateway log for the refusal reason.

## 5. Budget

Use a dedicated pilot project/key and the one short, priced request from step 3.
Wait until the key's `/key/info` shows **positive recorded spend**. A zero spend
value does not prove a budget was exercised; resolve pricing/accounting first.

Record the key's current maximum budget. In the administrator console or
`/key/update` API, temporarily lower that **key** budget below its already
recorded spend (for example half the recorded value). Confirm the stored cap,
then make one further short request. It must be refused before calling Bedrock.
Restore the original cap even if the assertion fails, and verify restoration.
No fixed number of tiny requests is assumed to exhaust an arbitrary dollar cap.

This changes the temporary key cap, not project policy. If testing through
`projects.toml` instead, use `discover`, `up`, then `provision` after the edit;
`up` intentionally refuses a catalogue that does not match current policy. Test
the shared team cap separately in the wider pilot, then restore the real budget.

## 6. Reconcile

Compare the gateway's reported spend with the profile's AWS usage. They will not
match exactly: cached tokens, interrupted streams and failed calls are counted
differently by the two systems. A large gap is a finding, not rounding.

## 7. Claude Code connection settings and managed policy

Launch through InferenceHub into a disposable code folder. Use ordinary
`.claude/settings.json`/`.claude/settings.local.json` files containing
`"env": {"CLAUDE_CODE_USE_BEDROCK": "1"}` to reproduce the previous setup;
test a user-level value too if one already exists. Keep unrelated permission
rules in place. Do not edit managed settings or your real user settings for this
check. Record the exact `claude --version` used.

In `/status`, expect `Command line arguments` among the settings sources. A short
text/tool task must reach the local gateway and the selected approved profile.
Verify the original ordinary settings files remain unchanged and normal
permission restrictions still apply. After exit (also test Ctrl+C), the temporary
`inferencehub-claude-*/settings.json` used by that session must be gone. Do not
copy its contents into logs: it contains the project key.

Have your administrator confirm an applicable managed permission restriction is
still enforced. If managed policy enforces a provider/endpoint, it must keep
precedence over InferenceHub's session settings. An incompatible managed policy
means the gateway needs an administrator-approved configuration before this step
can pass; do not remove or bypass that policy. Record if no managed policy exists
in the pilot environment, leaving managed-policy validation pending.

## Result

Record the LiteLLM version, the model, the region, the cost and the time. If
steps 0 to 7 pass, including budget refusal and usage reconciliation, continue
with [PILOT.md](PILOT.md). Record pending results explicitly while waiting for
AWS usage data; do not count them as passed.
