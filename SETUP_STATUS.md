# Setup status

## Current first-application trial

FACT-1 (**Slate**) recovered from its subtask-10 SDK buffer failure, completed all 13 developer subtasks and QA, and is now paused at **Gate 3**. The factory API is running and healthy. The first nine commits and partial subtask-10 files were preserved and privately backed up with SQLite, memory, audit and Claude session logs under `data/recovery/FACT-1-20261227T041652945326Z/`.

The SDK transport buffer is now 16,777,216 rather than its 1,048,576 default. A guarded development recovery command can verify earlier commits and retry unfinished subtasks while retaining the QA/deployment gate. All 59 offline tests pass, including real SDK parsing of a fake large message and SQLite recovery to Gate 3. See [recovery instructions](docs/RECOVERY.md).

The owner authorized recovery through QA, stopping before deployment, and subsequently authorized applying the schema, fixing the expired-session bug and rerunning QA. [Slate PR #1](https://github.com/sanketfirodiya/slate/pull/1) contains the implementation and QA changes. The draft-loss bug is fixed: a failed refresh during a save no longer forces a redirect that discards text. The latest sequential checks pass **561 unit tests, 25 configured browser cases, one separate no-settings browser case, and 36 hosted isolation checks**. Lint, type checking, the production build and bundle credential scan pass. The initial migration is applied to hosted Supabase, with all four tables protected by RLS; both dedicated test accounts can sign in. Real sign-up/confirmation email delivery and Vercel production behavior remain unverified. Gate 3 is not approved.

The owner's GitHub permission update is now verified: a dry-run push from the factory container succeeds for Slate's implementation branch. The earlier HTTP 403 is resolved. Parallel review/test sessions previously interfered with shared build output and memory use, so the follow-up validation ran sequentially. Chromium and its standard Linux libraries were installed in the current container for browser QA; the factory image recipe does not yet include them. The graph still does not turn a review verdict or failing test count into automatic gate rejection.

The original setup record below is historical; its disabled-processing/no-app statements describe the period before FACT-1 started.

## Initial setup record (historical)

The local factory is running in Docker. Service connections are configured; ticket processing remains paused until the first controlled trial.

## Verified

- [Mission Control](http://127.0.0.1:8001) is reachable; Docker reports healthy.
- `/health`, `/` and `/api/state` return HTTP 200.
- Ticket processing is disabled; the webhook returns HTTP 503.
- Node 24.24.0, Vercel CLI 69.10.0 and the bundled Claude Code runtime are installed.
- SQLite checkpoints live in the bind-mounted `data/` directory.
- 53 local tests pass, including rejection at every gate, resuming a paused gate after reopening SQLite, the Git credential helper's host restrictions, and useful Slack failure logs that exclude webhook secrets.
- Created Linear team **Software Factory** (`FACT`) and the [software factory project](https://linear.app/sanketf/project/software-factory-158de81370bc).
- Verified all eight required workflow states through the Linear API. Team/project IDs are saved in `.env`.
- Existing services on host port 8000 were left running; this factory uses host port 8001.
- All required credential entries are present. Read-only API checks passed for Anthropic, GitHub, Vercel, Supabase and Linear.
- The updated factory GitHub token successfully created a private empty test repository.
- Linear, GitHub and Supabase MCP sessions initialized and listed their tools successfully.
- Vercel browser authorization completed. A fresh session in the factory container reused the saved OAuth credentials and listed its tools successfully.
- A factory-specific ngrok tunnel reaches the service on port 8001; the public health endpoint returned HTTP 200. The existing port-8000 tunnel was preserved.
- Registered the **Software Factory** Linear webhook for the `FACT` team, using the local signing secret. Webhook delivery is disabled until the first controlled run. Its ID and current public URL are stored in `.env`.
- Configured the container's Git credential helper and copied the existing local Git author/committer identity into `.env`.
- Verified private-repository Git access and a local temporary commit from inside the container, without pushing application code.
- Enabled the Slack app's Messages tab and delivered the authorized setup notification successfully (HTTP 200 `ok`) to **Software Factory → Messages**.
- Created the personal repository [sanketfirodiya/software-factory](https://github.com/sanketfirodiya/software-factory), now public. `origin` points there; `upstream` points to the original repository.

## Remaining

Before a first trial, enable the **Software Factory** Linear webhook and `FACTORY_ENABLED` together after checking the tunnel address. No application build has been started.

Slack notification delivery is verified. The initial HTTP 500 was caused by `messages_tab_disabled`; enabling **App Home → Display Messages tab** fixed it. Slack failures are nonfatal, and approval decisions happen in Linear. The Supabase token's read-only project access is verified; application provisioning and database write permissions are not verified by the health check. Follow [GETTING_STARTED.md](GETTING_STARTED.md).

The temporary empty private repository `factory-permission-check` remains because the available API credentials cannot delete repositories. It contains no code and can be removed through GitHub's repository settings.

Keep `FACTORY_ENABLED=false` until the first controlled run is wanted. No application ticket, app repository, Vercel app, Supabase app or paid agent session was created during setup.

The setup changes are maintained on `main` in the personal repository. Credentials, OAuth caches, runtime workspaces, logs and SQLite checkpoints are excluded from commits.
