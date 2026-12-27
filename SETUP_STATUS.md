# Setup status

## Current first-application trial

FACT-1 (**Slate**) completed the first factory trial and is **Done**. The owner approved Gate 3 by moving it to In Deploy. The factory verified a preview, merged [Slate PR #1](https://github.com/sanketfirodiya/slate/pull/1), deployed production, and passed 24 live browser cases. Slate is live at **https://slate-rosy-seven.vercel.app**. The factory API is healthy. Earlier recovery backups, including the first nine commits, partial subtask-10 files, SQLite, memory, audit and Claude session logs, remain private under `data/recovery/FACT-1-20261227T041652945326Z/`.

The SDK transport buffer is now 16,777,216 rather than its 1,048,576 default. A guarded development recovery command can verify earlier commits and retry unfinished subtasks while retaining the QA/deployment gate. All 59 offline tests pass, including real SDK parsing of a fake large message and SQLite recovery to Gate 3. See [recovery instructions](docs/RECOVERY.md).

The draft-loss bug is fixed: a failed refresh during a save no longer forces a redirect that discards text. The pre-deploy checks passed **561 unit tests, 25 configured browser cases, one separate no-settings browser case, and 36 hosted isolation checks**, plus lint, type checking, build and bundle credential scanning. The subsequent production run passed 24 browser cases; its no-settings case was skipped because production is configured. The initial migration is applied to hosted Supabase, with all four tables protected by RLS. Deployment verified it without reapplying it. Vercel received only the three public application settings. The merge commit `e45ff50ad31497be2db273d0542cfdf33bb82b2f` has the same Git tree as reviewed commit `3bb622c`; production deployment `dpl_96eocBNykYDmDEniNgKCVqEbb5MB` is READY. Real sign-up/confirmation/resend/reset email delivery remains unverified.

The owner's GitHub permission update is now verified: a dry-run push from the factory container succeeds for Slate's implementation branch. The earlier HTTP 403 is resolved. Parallel review/test sessions previously interfered with shared build output and memory use, so the follow-up validation ran sequentially. Chromium and its standard Linux libraries were installed in the current container for browser QA; the factory image recipe does not yet include them. The graph still does not turn a review verdict or failing test count into automatic gate rejection.

The first In Deploy event missed an offline temporary ngrok hostname. A factory-specific route to host port 8001 was restored on the existing ngrok agent without changing its port-8000 route. The existing Linear webhook was updated, and FACT-1 was briefly moved to In QA and back to In Deploy to deliver a genuine replacement approval event. The factory then completed the normal deployment workflow. The current tunnel URL is saved in the ignored `.env`; temporary tunnel addresses still need updating after agent restarts.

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
