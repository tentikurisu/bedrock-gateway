# Bedrock Project Gateway

A local LiteLLM gateway and project launcher for Claude Code, initially configured for **London (`eu-west-2`)**. Download this folder, run Setup, and use the menu. The same source works on Windows, macOS and Linux with Python 3.11+; the live gateway also needs Docker Compose, AWS credentials and Claude Code.

This is a proof of concept. It includes a working offline catalogue demo. Real model calls require your workplace AWS environment; a successful offline demo does not establish model availability or Claude Code compatibility.

## Start here

**Windows:** extract the ZIP, open the folder, and double-click **`Setup.cmd`**. It creates `.venv` inside the project, installs dependencies there, and opens the menu. Python must already be installed and available as `py` or `python`.

**macOS / Linux:** extract the ZIP and run:

```sh
sh setup.sh
```

Choose **1 — Try demo** first. A project screen opens at <http://127.0.0.1:8080>, with two synthetic profiles and an excluded cross-region example. No AWS login, Docker, or model calls are needed. Ctrl+C returns to the menu.

The setup script needs internet access to install Python dependencies. It does not install system software or change your AWS configuration. On another computer, download the source and run Setup again; do not copy `.venv` between computers.

## Connect a real project

1. Install Docker Desktop / Docker Compose, AWS CLI and Claude Code using your workplace's approved method. Start Docker. Sign in with your existing AWS profile, for example `aws sso login --profile work`.
2. Run Setup and choose **2 — Configure a project**. Enter your AWS profile, project ID, and either exact application inference profile ARNs or an exact project tag key/value. The default tag key is `Project`; change it to match your organisation.
3. The tool lists matching profiles, validates their destination regions, and asks which exact underlying model IDs you approve. An empty model allowlist authorizes no models. A model being discovered does not prove the role can invoke it.
4. Choose **3 — Start gateway + open project screen**. This starts LiteLLM and PostgreSQL, waits for startup, provisions the project teams/keys, and opens the project screen. Docker downloads the images on first use.
5. Copy your project's `key` value from `state/client-keys.json` into the project screen. Use **4 — Launch Claude Code** from the menu to select a project and model. Keys are never placed in the copied command.

The initial AWS role needs `bedrock:ListInferenceProfiles`, `bedrock:GetInferenceProfile` and `bedrock:ListTagsForResource`. Invocation needs `bedrock:InvokeModel` and `bedrock:InvokeModelWithResponseStream` for the approved profiles and their backing foundation models. Explicit ARN selection avoids tag reads. AWS SSO credentials are mounted read-only into the local container; rerun your normal SSO login when they expire. A company SSO/credential-process setup may need a different container credential arrangement.

The generated `state/iam-policy.json` is a scoped runtime-role starting point. The discovery identity may need broader **read** access to inspect candidate profiles/tags. Apply IAM changes through your existing AWS administration process. This tool does not change IAM or create inference profiles.

## What it provides

| Capability | Implementation |
|---|---|
| Claude Code → Bedrock | Claude Code sends Anthropic `/v1/messages` to LiteLLM; LiteLLM invokes the selected application inference profile. |
| Familiar application API | Existing Anthropic SDK callers can keep their Messages calls and change base URL, key and model alias. |
| Project catalogue | CLI discovery plus a local web screen showing profile name, ARN, base model, alias and verified region. |
| Project identity | A restricted virtual key and LiteLLM team per project. Identity comes from the authenticated key, not a client-supplied project field. |
| Approved models | Exact foundation model ID approval **and** project tag/ARN matching. Request-time checks and `/v1/models` listing both enforce project membership. |
| Regional restriction | Inspect `GetInferenceProfile.models[].modelArn`; require every destination to be in the configured region. Never infer residency from the profile name or source ARN alone. |
| Project budgets | Native LiteLLM key and shared team budgets, backed by persistent PostgreSQL. Default $10 per 30 days; editable per project. |
| Request limits | Estimated input tokens (including system prompt and tools), output `max_tokens`, input bytes, request rate and parallelism. |
| Admin console | LiteLLM at <http://127.0.0.1:4000/ui>. Username `admin`, password in `.env`. |
| No surprise premium fallback | No configured cross-model fallbacks. The launcher maps Claude's model tiers and subagent default to the selected alias. |

The portal runs on loopback and only reads the catalogue/credential information. It holds a pasted project key in page memory, does not persist it, and has no master-key access. The live request path is directly **Claude Code → LiteLLM → Bedrock**; the portal does not relay prompts.

## Commands and settings

After Setup, use `.venv\Scripts\python.exe` on Windows or `.venv/bin/python` on macOS/Linux. Activating that environment also lets you use `python` or `bedrock-gateway`.

```sh
python -m bedrock_gateway menu
python -m bedrock_gateway demo
python -m bedrock_gateway doctor
python -m bedrock_gateway init --aws-profile work
python -m bedrock_gateway configure
python -m bedrock_gateway discover --aws-profile work
python -m bedrock_gateway render
python -m bedrock_gateway up
python -m bedrock_gateway provision
python -m bedrock_gateway portal
python -m bedrock_gateway models --project payments
python -m bedrock_gateway claude --project payments
python -m bedrock_gateway down
```

`projects.toml` is the administrator's configuration. `projects.example.toml` documents its fields. Multiple `[projects.<id>]` sections are supported. Explicit `profile_arns` take precedence over tag matching. `approved_model_ids` must contain exact backing foundation model IDs, without `bedrock/`, wildcards or geographic prefixes.

When changing model approvals, profile assignments or context limits: edit `projects.toml`, run `discover`, run `up`, and run `provision`. `up` recreates the gateway container to load the new catalogue and keeps the database volume. Existing saved keys are updated rather than recreated. Revoke obsolete project keys in the admin console before removing a project from configuration; removal from the catalogue prevents new calls after restart, but does not delete the database credential.

The catalogue expires after 24 hours by default. Rediscover, restart and provision at least daily during a pilot. A request-time hook rechecks each profile's identity, ACTIVE status and actual destinations against AWS every 60 seconds; verification failures deny inference. This cached check leaves a short verification interval, so enforce the organisation's regional policy with IAM/SCPs as well. Profile discovery snapshots alone are not an AWS residency boundary.

Gateway port: `4000`. Project screen port: `8080` (override with `portal --port 8081`). Both bind to `127.0.0.1`. `down` stops services and retains the database volume. `doctor` checks local commands without probing credentials or invoking a model.

## Existing application example

Use a **project** key and one of its aliases. Keep the existing Anthropic SDK call style:

```python
import os
from anthropic import Anthropic

client = Anthropic(
    base_url="http://127.0.0.1:4000",
    api_key=os.environ["PROJECT_GATEWAY_KEY"],
)
response = client.messages.create(
    model=os.environ["PROJECT_MODEL_ALIAS"],
    max_tokens=1024,
    messages=[{"role": "user", "content": "Explain this function."}],
)
```

Native boto3/Bedrock SDK compatibility is **not included** in this first version. Those integrations need a separately tested Bedrock entry point/adapter. This version concentrates on Claude Code and the Anthropic Messages interface.

## Limits of this proof of concept

- **Model support needs a workplace trial.** The demo uses invented profile ARNs and example model IDs. It is not a London availability list. Models requiring cross-region profiles are excluded even if that means no Claude option is available. Nemotron's tool use and Claude Code behaviour must be tested on the selected model/version.
- **Context is estimated.** The preflight tokenizer operates on the serialized prompt, system instructions and tool definitions. It is not the provider's exact token count. The byte cap and output parameter cap are deterministic; the model's actual context window is still enforced by Bedrock. The POC accepts text and tool calls, and rejects image/document/audio/video payloads.
- **Non-Claude feature differences remain.** Converse routes permit LiteLLM to drop unsupported optional provider parameters. Claude-only thinking, caching, search, auto-mode and beta features are not promised for Nemotron. The launcher sets the output cap and routes model tiers through the selected gateway alias. Claude settings in user/project/managed files can override environment values; use `/status` and gateway logs to confirm the route.
- **Budgets are gateway accounting.** PostgreSQL is required. Unknown pricing is blocked; application profile routes carry `base_model` for pricing and capability lookup. Reservation and fail-closed enforcement are enabled through LiteLLM, but spend estimates, token pricing, cache accounting and in-flight calls can differ from the AWS bill. Reconcile the pilot against AWS profile usage. The master key is for administration, and this project's hook rejects it for inference.
- **Local administration is file-based.** Use `projects.toml` for approvals and request caps, then rediscover/restart/provision. Use LiteLLM's UI for budgets and usage; a later provision applies the configured budget again. There is no custom web editor, SSO, automatic policy reconciler, or ready-to-deploy AWS stack in this POC.

## Moving to a persistent AWS service

The same generated LiteLLM config and hook can run in an ECS/Fargate container in **eu-west-2**. Replace the local database with RDS PostgreSQL, use a task IAM role instead of mounted workstation credentials, keep secrets in Secrets Manager, and put the gateway behind your internal TLS/authentication entry point. Mount the package, hook and validated catalogue into that image.

For a team service, add per-developer keys within the project teams, an authenticated project selector, scheduled profile reconciliation with controlled config rollout, shared Redis before scaling to multiple gateway replicas, and monitoring of budgets against AWS usage. Keep regional enforcement in IAM/SCPs and avoid default global/cross-region model aliases. Review LiteLLM licensing for the desired SSO and advanced administration features before choosing that rollout.

## Local development and publishing your copy

```sh
python -m pip install -e ".[test]"
python -m pytest -q
# Optional real LiteLLM hook/route checks:
python -m pip install "litellm[proxy]==1.113.4"
python -m pytest -q
```

The repository includes GitHub Actions tests and an artifact build. Nothing in Setup connects to GitHub. Initialize Git in this folder, review the files, and push to a repository you create. `.env`, `state/`, local environments and backups are ignored. Keep your real `projects.toml` private too; it can contain account identifiers and profile ARNs. The download package excludes it.

Tests cover discovery pagination, single-region destinations, denied tag reads, explicit profile selection, exact approvals, stale catalogues, project isolation, context/output checks, provider override rejection, the web catalogue, key provisioning and actual LiteLLM hook/route integration when installed. Live AWS, Docker Compose and Claude Code acceptance steps are in [ACCEPTANCE.md](ACCEPTANCE.md).

## References

- [LiteLLM Anthropic-compatible Messages endpoint](https://docs.litellm.ai/docs/anthropic_unified)
- [Claude Code through LiteLLM with other models](https://docs.litellm.ai/docs/tutorials/claude_non_anthropic_models)
- [LiteLLM request hooks](https://docs.litellm.ai/docs/proxy/call_hooks)
- [LiteLLM virtual keys](https://docs.litellm.ai/docs/proxy/virtual_keys)
- [LiteLLM budgets and database requirements](https://docs.litellm.ai/docs/proxy/fail_closed_budgets)
- [AWS inference profiles and destination-region validation](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-support.html)
- [AWS application inference profiles](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles.html)
