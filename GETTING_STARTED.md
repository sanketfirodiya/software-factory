# Your software factory

This is your [personal software-factory repository](https://github.com/sanketfirodiya/software-factory), based on [minimum-viable-factory](https://github.com/ashtilawat/minimum-viable-factory) commit `4a04b4eaeb2782735c0aa260dd0504b2931f9c92`. Development is on `main`. The `origin` remote points to your repository; `upstream` preserves the original source.

The factory uses the upstream stack: Python, LangGraph, Claude Code, Linear, GitHub, Vercel, Supabase and Slack. There is no application project yet. `FACTORY_ENABLED=false` keeps incoming tickets from starting agent sessions while setup is in progress. The dashboard works with processing disabled. This machine already uses host port 8000 for another service, so the factory uses host port 8001 (`FACTORY_PORT`) and container port 8000.

## 1. Add credentials locally

Open `.env` in this folder. It was created with owner-only file permissions and is excluded from Git and the Docker build context. Enter credentials there, not in chat. Values in this file take precedence over inherited shell variables.

| Setting | Where to obtain it |
| --- | --- |
| `ANTHROPIC_API_KEY` | [Anthropic Console](https://console.anthropic.com/settings/keys); this factory uses the API key for agent sessions |
| `LINEAR_API_KEY` | [Linear API settings](https://linear.app/settings/api); give the key access to the dedicated factory team |
| `LINEAR_TEAM_ID` | UUID of your dedicated Linear team |
| `LINEAR_PROJECT_ID` | UUID of the `software factory` project in that team |
| `LINEAR_WEBHOOK_SECRET` | Signing secret from the webhook configured in step 4 |
| `GITHUB_TOKEN` | [GitHub token settings](https://github.com/settings/tokens); the factory needs repository creation, code, issues and pull requests access for its app repos |
| `GITHUB_ORG` | Your GitHub username or organization that will own generated app repos |
| `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL` | Git author identity for commits made by agents |
| `GIT_COMMITTER_NAME`, `GIT_COMMITTER_EMAIL` | Git committer identity; normally use the same values as the author |
| `VERCEL_TOKEN` | [Vercel token settings](https://vercel.com/account/settings/tokens); used by the Vercel CLI |
| `SUPABASE_TOKEN` | [Supabase access tokens](https://supabase.com/dashboard/account/tokens); management access for the intended factory resources |
| `SLACK_WEBHOOK_URL` | Incoming webhook for your factory notification channel |

`SLACK_TOKEN` is optional: the orchestrator already posts directly through the incoming webhook. LangSmith is optional and tracing starts disabled. Do not add `WORKSPACE_DIR` or `DB_PATH` to `.env` when using Docker; Compose supplies the container paths.

This installation copied the Git identity from your existing local Git configuration into `.env`. Docker installs a credential helper that reads `GITHUB_TOKEN` for HTTPS `github.com` requests. It never stores the token in a remote URL or sends it to a different host. Missing credentials fail immediately instead of opening an interactive prompt.

## 2. Prepare Linear and Slack

Use a dedicated Linear team/project so the factory is isolated from other tickets. Create the project `software factory` and these exact workflow state names:

`Backlog`, `In Spec`, `In Arch`, `In Dev`, `In QA`, `In Deploy`, `Done`, `Blocked`.

Disable GitHub PR workflow automations for the factory team, since the orchestrator manages transitions. Copy the team and project UUIDs into `.env`. Linear's GraphQL API can list them with this read-only query, using your API key:

```graphql
query {
  teams { nodes { id name key } }
  projects { nodes { id name teams { nodes { id name } } } }
}
```

Once Docker is running, you can list those IDs directly after setting `LINEAR_API_KEY` and recreating the container:

```bash
docker compose exec factory python -m orchestrator.doctor --linear-ids
```

Create a [Slack app](https://api.slack.com/apps), enable Incoming Webhooks, add one to the channel you want to use, and put that URL in `.env`. The four agent MCPs are Linear, GitHub, Vercel and Supabase. Slack is handled directly by the orchestrator, so no Slack MCP login is required.

This installation sends notifications to the **Software Factory** app's **Messages** conversation. Its **App Home → Display Messages tab** setting must be enabled. With that setting disabled, Slack rejected messages with HTTP 500 and `messages_tab_disabled`. The setting is now enabled and a setup message was delivered successfully. Receiving notifications does not require enabling user replies in that tab; factory approvals still happen in Linear.

## 3. Start Mission Control

Run commands from this directory:

```bash
docker compose up -d --build
docker compose ps
curl http://127.0.0.1:8001/health
```

Open [Mission Control](http://127.0.0.1:8001). A successful health check returns `{"status":"ok"}`. This proves the local service is running, not that external credentials are valid.

```bash
docker compose exec factory python -m orchestrator.doctor
docker compose exec factory python -m orchestrator.doctor --online
```

The first command reports presence of required settings without printing values. The second validates API credentials and Linear team/project/workflow configuration using read-only requests. It does not start agents, send Slack messages or provision resources. Vercel's MCP login is separate, below.

These read-only checks do not prove write permissions. Repository creation has now been verified with the updated factory GitHub token. The Supabase check lists accessible projects, so it works with scoped tokens that do not have organization-listing permission. MCP connection checks are separate from these API checks.

If you edit `.env`, recreate the service before re-running the checks:

```bash
docker compose up -d --force-recreate
```

## 4. Configure the Linear webhook

Leave `FACTORY_ENABLED=false` while doing this:

```bash
ngrok http 8001
```

In Linear, go to Settings → API → Webhooks. Add an Issues webhook pointing at `https://YOUR-TUNNEL/webhook/linear`. Select only the dedicated factory team if the UI offers team scoping. Copy its signing secret into `LINEAR_WEBHOOK_SECRET`, then recreate the container.

This installation already has a webhook named **Software Factory**, scoped to the `FACT` team. It is disabled until the first controlled run. The configured webhook ID and current tunnel address are saved locally as `LINEAR_WEBHOOK_ID` and `FACTORY_PUBLIC_URL` in `.env`. The factory-specific tunnel targets port 8001; the existing port-8000 tunnel was left running.

The endpoint additionally checks the configured team and project IDs, ignores sub-issues and unrelated edits, and requires a state change. It intentionally returns HTTP 503 while processing is disabled. With ngrok's temporary URLs, update the Linear webhook URL whenever the tunnel hostname changes.

The dashboard and its read-only API share the factory port with the webhook (host port 8001 by default). An ngrok tunnel to that port makes them reachable through the tunnel too; close the tunnel when you are not using webhook delivery.

## 5. Authenticate Vercel's MCP connection

The upstream `@vercel/mcp` npm package is unavailable. This checkout uses [Vercel's official hosted MCP](https://vercel.com/docs/agent-resources/vercel-mcp), which uses browser OAuth in addition to the separate CLI token.

The one-time login for this installation is complete, and a fresh factory-container session successfully reused the saved credentials. Repeat the following login procedure only when reauthentication is required.

Run this on your Mac from the factory directory:

```bash
MCP_REMOTE_CONFIG_DIR="$PWD/data/mcp-auth" \
  npx --yes mcp-remote@0.19.1 https://mcp.vercel.com 3334 --bind-host 0.0.0.0
```

Complete the browser sign-in for your intended Vercel account/team. If no window opens, use the authorization URL printed in the terminal. After it reports a connection, stop it with Ctrl-C. The credential cache in `data/mcp-auth` is mounted into Docker so factory sessions can reuse it. Do not commit or share that folder.

The [mcp-remote documentation](https://github.com/punkpeye/mcp-remote) describes the credential cache and callback flags. The callback port does not need to be exposed on the running factory: this login step runs on your Mac. If reauthentication is needed, repeat it on your Mac.

## 6. Finish setup; keep the first app for later

Before enabling processing, verify:

- The container is healthy and Mission Control opens.
- `doctor --online` passes its API and Linear configuration checks.
- The Vercel MCP browser login has completed.
- Linear has the intended webhook URL and signing secret.
- Slack's incoming webhook targets the intended notification conversation.

Keep processing disabled until you are ready for the first controlled ticket. To enable it later, set `FACTORY_ENABLED=true`, recreate the container, enable the **Software Factory** webhook in Linear, and move a new parent ticket in the configured team/project to `In Spec`. Verify that the webhook still points to the active port-8001 tunnel before enabling delivery.

Starting a ticket provisions infrastructure before the first spec approval. The upstream infrastructure prompt creates public GitHub app repositories and provisions Vercel/Supabase. Review those choices before your first actual application run.

Approvals happen in Linear: `In Arch` approves the spec, `In Dev` approves architecture, and `In Deploy` approves QA/deployment. `Blocked` rejects a waiting gate. Mission Control is read-only. A completed or blocked ticket is not automatically restarted by another webhook; for a fresh trial use a new parent ticket.

## Daily commands

```bash
docker compose logs -f --tail=100 factory
docker compose stop
docker compose up -d
```

Runtime data persists in `data/` (SQLite checkpoints and MCP login), `memory/`, `audit/` and `workspace/`. Keep these together if you back up a paused run. Run only one factory process against a given data directory; duplicate suppression is process-local.

For a terminal developer-subtask failure, see [development recovery](docs/RECOVERY.md). The recovery command defaults to inspection only; an executing retry requires the API to be stopped, verifies earlier commits, preserves partial files, and retains Gate 3 before deployment.

For local Python development instead of Docker:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/python -m orchestrator.doctor
.venv/bin/python -m uvicorn orchestrator:app --host 127.0.0.1 --port 8001
```

The pinned `claude-agent-sdk` bundles the Claude Code executable; Node and the Vercel CLI are also needed for real local agent runs. Docker includes them. Stop the Docker service before running a local server on the same port or checkpoint database.

## Changes from upstream

- Explicitly loads and expands MCP configuration for every SDK session; uses the official hosted Linear, GitHub and Supabase MCP endpoints, plus the Vercel OAuth bridge. Removed the unused archived Slack MCP; Slack notifications keep using the existing direct webhook.
- Uses your GitHub owner setting and actual Linear issue identifiers, scopes tickets and workflow states to your team/project, and aligns sub-issue stage names with agent output sections.
- Connects rejection events to all three gates, stops rejected runs, and accepts only the expected approval state for the waiting gate.
- Ignores unrelated edits and completed-run retries, requires a webhook secret, and keeps processing explicitly disabled during setup.
- Honors local workspace paths, persists SQLite through Docker recreation, pins Python dependencies and includes the Vercel CLI.
- Treats missing SDK installations and SDK error results as failures rather than successful stub stages.
- Configures Git commit identity through `.env` and supplies the GitHub token through a host-restricted credential helper, so agent Git operations run without interactive prompts.

The tests cover local orchestration and mocked integrations. They do not establish that a paid agent can provision, build and deploy a real app. Agent-generated review/test reports still need human review at the gates.
