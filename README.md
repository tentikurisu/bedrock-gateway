# InferenceHub

Use Claude Code and applications that already speak the Anthropic Messages API with approved AWS Bedrock models, including alternatives to Claude where their capabilities are suitable. Keep model selection, project attribution, budgets and request limits in one place.

**InferenceHub** packages **LiteLLM** with project discovery, regional checks, a local project screen and a Claude Code launcher. LiteLLM handles API translation; InferenceHub handles onboarding and project policy. It starts as a local proof of concept, with a path towards a persistent shared AWS gateway.

**Linux and Windows are supported by the source and setup scripts, with Docker or Podman Compose. AWS access keys can come from terminal environment variables or the AWS credentials file. SSO and a GitHub connection are not required for those methods.** The initial inference region is **London (`eu-west-2`)**. Live AWS/container/Claude Code acceptance still needs testing in your workplace environment.

## How it works

```mermaid
flowchart LR
    A[Claude Code / Anthropic SDK app] --> B[Local LiteLLM gateway]
    B --> C[Project application inference profile]
    C --> D[Approved Bedrock model in eu-west-2]
    E[Project configuration and discovery] --> B
    B --> F[(PostgreSQL budgets and usage)]
```

An administrator selects a project's application inference profiles and approves their exact underlying model IDs. Discovery verifies that every destination is in the configured region, then exposes a project-scoped model alias. LiteLLM calls Bedrock using the selected **application inference profile ARN**, retaining project usage attribution.

Requests select an approved alias. Client provider/routing overrides, including
`model_id`, are rejected before provider dispatch; clients cannot substitute a
different profile behind an approved alias.

The project screen shows profile names, model IDs, ARNs, aliases, region and configured limits. The request path is **Claude Code → LiteLLM → Bedrock**; the screen does not relay prompts. Existing Anthropic SDK calls keep their request shape and configure a gateway URL, project key and alias. Native boto3/Bedrock-runtime API compatibility is not included in this first version.

## Prerequisites

| Requirement | Linux | Windows |
|---|---|---|
| Python 3.11+ | `python3`, with venv/pip support for your distribution | `py` or `python` on PATH |
| Container engine + Compose | Docker with Compose v2, or Podman + podman-compose (work target: **5.8.2 / 1.6.0**) | Docker Desktop using Linux containers, or a running Podman machine with a working Compose provider |
| Claude Code | Installed and available as `claude` | Installed and available as `claude` |
| AWS credentials | Terminal access keys or existing credentials file | Terminal access keys or existing credentials file |

The AWS CLI is optional for key/file authentication, but useful for checking identity and permissions. Setup downloads Python packages and container images, so use your workplace's normal installation and network settings. It creates `.venv` inside this folder and does not install system packages, container engines or Compose providers.

On Linux, run setup as your normal user with Docker access or working rootless Podman. Running through `sudo` can change the home directory and remove exported AWS variables. If Python's venv/pip support is missing, install it through your distribution's normal package-management process first.

## Using Podman at work

The Podman path targets **Podman 5.8.2 with podman-compose 1.6.0**. Their Compose
files are checked with the real 1.6.0 parser; a live rootless Linux/Bedrock trial
is still required. Confirm your approved installation first:

```sh
podman --version
podman-compose --version
export GATEWAY_CONTAINER_ENGINE=podman
sh setup.sh doctor
sh setup.sh
```

Configure your AWS credentials/project as below. Then choose **9 — Choose Docker
or Podman** and select `podman`, or run `sh setup.sh engine podman` after `init`.
This saves `GATEWAY_CONTAINER_ENGINE=podman` in the local `.env`. You can then
use the usual menu and `up`, `down`, `ps`, `logs` commands. For example:

```sh
sh setup.sh up
sh setup.sh ps
sh setup.sh logs
```

Without a selection, `auto` tries working Docker Compose first, then Podman.
A terminal `GATEWAY_CONTAINER_ENGINE` overrides the saved choice. When
`podman-compose` is on PATH, the launcher sets `PODMAN_COMPOSE_PROVIDER` to that
executable so Podman's wrapper does not pick Docker Compose instead. An explicit
terminal `PODMAN_COMPOSE_PROVIDER` is respected. [Podman provider selection](https://docs.podman.io/en/v5.8.2/markdown/podman-compose.1.html)

The launcher automatically includes `compose.podman.yaml`, adding SELinux `z`
labels only to the three read-only project mounts. AWS credential files and
private state stay on the host; it does not change their ownership/permissions.
Images use explicit registries to avoid Podman short-name prompts. On Windows,
the Podman machine must already be running and able to share the project folder.

Docker and Podman have separate databases/volume stores. Choose one engine for
daily use; switching does not transfer budgets, usage or keys. The launcher
does not switch engines after a container operation fails.

## Start on Linux or Windows

Download/extract the source folder or clone your own repository. Supply credentials using either method below, then run:

```sh
# Linux, from the tool folder:
sh setup.sh
```

```powershell
# Windows PowerShell, from the tool folder:
.\Setup.cmd
```

Windows users can also double-click `Setup.cmd` when using file-based credentials. **Terminal-only variables require starting Setup from that same terminal**; File Explorer does not inherit a separate terminal's variables.

Choose **1 — Try demo** to see the interface without AWS, containers or model calls. It displays synthetic example profiles, not an availability list. Choose **2 — Configure a project** for real discovery, then **3 — Start gateway + open project screen**.

## AWS login option A: terminal environment variables

Use the access-key pair supplied by your workplace. These values are placeholders.

```sh
# Linux:
export AWS_ACCESS_KEY_ID='YOUR_ACCESS_KEY_ID'
export AWS_SECRET_ACCESS_KEY='YOUR_SECRET_ACCESS_KEY'
export AWS_DEFAULT_REGION='eu-west-2'
# Include only when your credentials have a session token:
export AWS_SESSION_TOKEN='YOUR_SESSION_TOKEN'
sh setup.sh
```

```powershell
# Windows PowerShell:
$env:AWS_ACCESS_KEY_ID = 'YOUR_ACCESS_KEY_ID'
$env:AWS_SECRET_ACCESS_KEY = 'YOUR_SECRET_ACCESS_KEY'
$env:AWS_DEFAULT_REGION = 'eu-west-2'
# Include only when your credentials have a session token:
$env:AWS_SESSION_TOKEN = 'YOUR_SESSION_TOKEN'
.\Setup.cmd
```

Choose `env` in the wizard, or leave `auto` selected. No named profile or `.aws` directory is needed. If switching to a key pair without a session token, remove any old `AWS_SESSION_TOKEN` from the terminal.

Host discovery and the container gateway use the same selected key pair. Keys pass to Docker/Podman through the subprocess environment; setup does not write them into source, `projects.toml`, generated YAML or the tool's `.env`. The container retains its supplied environment until recreated. After renewing terminal credentials, run **Start gateway** again from the terminal containing the new values.

## AWS login option B: credentials file

Use your existing credentials file at `~/.aws/credentials` on Linux or `%USERPROFILE%\.aws\credentials` on Windows. For example:

```ini
[work]
aws_access_key_id = YOUR_ACCESS_KEY_ID
aws_secret_access_key = YOUR_SECRET_ACCESS_KEY
# Include only when supplied with temporary credentials:
aws_session_token = YOUR_SESSION_TOKEN
```

Choose `profile` in the wizard and enter `work`. If the file uses `[default]`, enter `default`. A separate AWS config file is not needed for a simple access-key profile. More advanced SSO/role profiles depend on your normal host-side SDK login and still need workplace acceptance testing; they are not required for access-key file authentication.

The host resolves only the selected profile with Boto3 and supplies a credential
snapshot to Docker/Podman through its environment. Source files and SSO caches stay on
the host, so owner-only credentials files work without widening their permissions.
Custom locations work through `AWS_SHARED_CREDENTIALS_FILE` and `AWS_CONFIG_FILE`.
Refresh/rotate credentials on the host and recreate the gateway afterwards; the
container does not automatically renew this snapshot. Container engine administrators can
inspect its environment, so treat engine access as access to those credentials.

**Selection rules:** `auto` uses a complete terminal key pair first, otherwise a file profile. A partial terminal pair produces an error. `env` requires terminal keys. `profile` selects the saved file profile even if terminal access keys or a different `AWS_PROFILE` exist. An explicit `--aws-profile work` also selects file authentication; explicit discovery selections are saved for the next gateway start. Only the chosen mode/profile name is stored as `GATEWAY_AWS_AUTH` / `GATEWAY_AWS_PROFILE` in the local `.env`.

An **AWS credentials profile** selects an account/role. A **Bedrock application inference profile** identifies a model resource for project usage/billing. They are different things.

## Configure your first project

Choose **2 — Configure a project** and provide:

| Input | Example / meaning |
|---|---|
| AWS authentication | `env`, `profile` or `auto` |
| Credentials profile | `work` or `default`; prompted only for file authentication |
| Project ID and display name | `payments` / `Payments development` |
| Application inference profiles | Exact approved ARNs, or a project tag key/value |
| Budget | Default **$10 USD per 30 days** |
| Output cap | Default **4,096 tokens per request** |
| Estimated input cap | Default **32,000 tokens per request** |

For the first trial, explicit ARNs are useful if the project's tag convention is unknown. With a blank ARN list, the wizard asks for a tag key/value. Explicit ARNs take precedence over tags. The tool reads existing profiles; it does not create profiles or change IAM.

Running the wizard again on an existing project keeps everything you did not change: press Enter to keep a value, and the way the project selects profiles stays as it was until you deliberately switch it. Limits the wizard does not ask about — the byte cap, the rate limit and the parallel request cap — are only ever changed by editing `projects.toml`.

Discovery checks actual `GetInferenceProfile.models[].modelArn` destinations. A London source ARN alone does not prove London-only inference. Cross-region, inactive, unverifiable and unapproved profiles are excluded. The wizard asks which exact backing foundation model IDs you approve; an empty allowlist authorizes no models. Discovery does not prove permission to invoke a model.

If several eligible profiles serve the same approved model, discovery excludes
all of those matches as ambiguous. Narrow the project selector to exactly one
application profile ARN for that model. The alias remains stable when you
deliberately switch profiles; API result order never selects a billing profile.

Your identity needs `bedrock:ListInferenceProfiles`, `bedrock:GetInferenceProfile`, and, for tag selection, `bedrock:ListTagsForResource`. Invocation needs `bedrock:InvokeModel` and `bedrock:InvokeModelWithResponseStream` on approved profiles and their backing models. `state/iam-policy.json` is a runtime-role starting point; discovery may need broader read permissions. Apply IAM changes through your existing administration process.

## Start the gateway and launch Claude Code

Choose **3 — Start gateway + open project screen**. It starts LiteLLM/PostgreSQL using the selected engine, waits for startup and provisions project teams/keys. The first run downloads the container images.

- Project screen: <http://127.0.0.1:8080>
- LiteLLM endpoint: <http://127.0.0.1:4000>
- Administrator console: <http://127.0.0.1:4000/ui>

Copy your project's `key` from `keys/client-keys.json` into the project screen. It lists only permitted profiles and holds that key in page memory without persisting it. The administrator username is `admin`; the generated password is in `.env`.

On upgrade, legacy `state/client-keys.json` is migrated before startup,
provisioning or launch. Existing credentials are retained; conflicting files stop
the operation for explicit resolution. Only the sanitized `state/runtime/`
catalogue/configuration is mounted into the gateway. Private keys and host-only
state remain outside that mount.

Leave the screen running and use another terminal for Claude Code, or press Ctrl+C to return to the menu while the containers continue running. Choose **4 — Launch Claude Code**, select the project, enter your code folder and choose a model. Direct launch is also supported:

```sh
# Linux: absolute paths allow launching from another directory.
sh /path/to/inferencehub/setup.sh claude --project payments --cwd /path/to/your-code
```

```powershell
# Windows PowerShell:
& 'C:\Dev\inferencehub\Setup.cmd' claude --project payments --cwd 'C:\Dev\your-code'
```

The launcher supplies a private temporary JSON file with `claude --settings` and
maps Claude's tiers/subagent default to the chosen alias. Its connection settings
override ordinary user/project/local settings, including a saved
`CLAUDE_CODE_USE_BEDROCK=1`. Empty provider/auth values prevent those older settings
from restoring direct Bedrock routing or old credentials. The file contains the
project gateway key, contains no AWS credentials and is removed when the launcher
exits, including on launch errors. Existing Claude settings files are not edited.

Managed organisation policy keeps precedence. The launcher leaves normal settings
sources, permission rules and managed controls enabled; it cannot force the
gateway where your administrator requires another connection. Use `/status` to
check the active settings sources and gateway logs to confirm actual routing.
Try a short text task followed by a harmless tool-based task, then check the chosen
profile's AWS usage. See [Claude's settings precedence](https://code.claude.com/docs/en/settings#settings-precedence).
`--settings` is reserved by this launcher; keep other preferences in your normal
Claude settings files.

## Admin controls and daily use

`projects.toml` is the source of project policy; `projects.example.toml` explains its fields. Multiple `[projects.<id>]` sections are supported. Approve exact foundation model IDs without `bedrock/`, wildcards or geographic prefixes.

Native LiteLLM key/shared-team budgets use persistent PostgreSQL. The tool adds estimated-input, output, input-byte, rate and parallelism controls. No cross-model fallback is configured. The LiteLLM console provides budget/usage inspection; later provisioning reapplies configured budgets.

After changing policy or refreshing discovery, run from the tool folder in a terminal with your credentials:

```sh
# Linux:
sh setup.sh discover
sh setup.sh up
sh setup.sh provision
```

```powershell
# Windows:
.\Setup.cmd discover
.\Setup.cmd up
.\Setup.cmd provision
```

`up` recreates the gateway to load changes/renewed credentials and retains the database. Allow startup to finish before `provision`. The catalogue expires after 24 hours, so refresh at least daily during this pilot. The hook also rechecks profile status/destinations against AWS every 60 seconds and denies unverifiable requests. Enforce regional restrictions in IAM/SCPs too; cached application checks are not a residency boundary.

Run `preflight` before starting the gateway. It checks that LiteLLM can tokenise, price and route every approved model; a model that fails would otherwise be refused at the first request with an unexplained error. It needs LiteLLM, which the host tool does not install, so run it either with `python -m pip install "litellm[proxy]==1.113.4"` or inside the running gateway with `docker compose exec gateway python -m bedrock_gateway.preflight --catalog /app/state/catalog.json`. For Podman, replace `docker compose` with `podman compose -f compose.yaml -f compose.podman.yaml`; these direct commands run from the tool folder.

Choose **6 — Stop gateway** to stop containers while retaining usage data. **7 — Refresh profiles** re-reads AWS and **8 — Check approved models** runs the preflight. `doctor` checks local commands without model calls; AWS CLI/Git are optional there. Other examples (on Windows replace `sh setup.sh` with `.\Setup.cmd`):

```sh
sh setup.sh init --aws-auth env
sh setup.sh init --aws-auth profile --aws-profile work
sh setup.sh discover --aws-auth env
sh setup.sh discover --aws-profile work
sh setup.sh preflight
sh setup.sh models --project payments
sh setup.sh portal --port 8081
sh setup.sh ps
sh setup.sh logs
sh setup.sh down
```

After activating `.venv`, you can also use the `inferencehub` command. The Python module entry point remains `python -m bedrock_gateway`.

## Existing application example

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

## Proof-of-concept limits

- Real model access, Docker/Podman credential handling and Claude Code tool loops need a workplace trial. The synthetic demo is not evidence of regional model availability. Profiles requiring cross-region inference are excluded even if that leaves no Claude choice.
- Input-token limits are tokenizer estimates over serialized prompts, system instructions and tools. Byte/output caps are deterministic; Bedrock enforces actual model context. This POC accepts text/tool calls and rejects image/document/audio/video payloads.
- API translation does not guarantee coding quality or Claude feature parity. Every approved profile is reached through the Bedrock **Converse** route, because an application inference profile ARN names no provider and LiteLLM refuses the invoke route for it. Converse accepts fewer optional parameters than the Anthropic Messages API, so unsupported ones are dropped; thinking and tool calls are kept. Thinking, caching, search, auto-mode and beta features need model-specific testing.
- Gateway budgets require PostgreSQL and token/pricing accounting. Unknown pricing is blocked; profiles carry `base_model` for lookup. Budgets/reservations are not an exact AWS billing ceiling: reconcile prices, caching, interruptions and in-flight calls against AWS usage. The master key is for administration and the hook rejects it for inference.
- Policy editing is file-based. There is no custom browser editor, automatic profile reconciliation, SSO administration or deployable AWS infrastructure stack yet. Revoke obsolete project keys before removing projects; catalogue removal blocks calls after restart but does not delete database credentials.

## Future shared AWS service

Run the same package, LiteLLM config and hook in ECS/Fargate in `eu-west-2`. Replace local PostgreSQL with RDS and workstation keys with a task IAM role. Store service secrets in Secrets Manager and provide an internal TLS/authentication entry point.

For a persistent team service, add per-developer keys inside project teams, an authenticated selector, scheduled profile reconciliation/config rollout, shared Redis before multiple replicas, and AWS usage reconciliation. Review LiteLLM licensing for desired SSO/advanced admin features.

## Development and publishing your copy

```sh
python -m pip install -e ".[test]"
python -m pytest -q
# Optional actual LiteLLM proxy integration checks:
python -m pip install "litellm[proxy]==1.113.4"
python -m pytest -q
python scripts/package.py
```

Linux/Windows CI jobs are included; local Windows tests do not establish Linux
runtime acceptance. Before relying on a live deployment, check project isolation,
profile attribution, streaming/tool use, database persistence and budget refusal
with your workplace's approved credentials and models.

The ZIP packager uses a source allowlist. `.env`, `state/`, `keys/`, `.venv`, the real `projects.toml`, backups and caches are ignored by Git and excluded from the download. Local development notes and agent instructions are also excluded. Keep account/profile-specific settings local. Commit the generic source and push to a repository you create. Setup does not connect to GitHub or publish anything.

## References

- [LiteLLM Anthropic Messages endpoint](https://docs.litellm.ai/docs/anthropic_unified)
- [Claude Code with other models through LiteLLM](https://docs.litellm.ai/docs/tutorials/claude_non_anthropic_models)
- [LiteLLM request hooks](https://docs.litellm.ai/docs/proxy/call_hooks)
- [LiteLLM virtual keys and budgets](https://docs.litellm.ai/docs/proxy/fail_closed_budgets)
- [Boto3 credential environment variables and files](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html)
- [Docker environment-variable passthrough](https://docs.docker.com/compose/how-tos/environment-variables/set-environment-variables/)
- [AWS inference profile destination-region validation](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-support.html)
