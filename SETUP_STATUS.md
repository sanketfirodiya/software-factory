# Setup status

The local factory is running in Docker. Cloud setup remains incomplete.

## Verified

- [Mission Control](http://127.0.0.1:8001) is reachable; Docker reports healthy.
- `/health`, `/` and `/api/state` return HTTP 200.
- Ticket processing is disabled; the webhook returns HTTP 503.
- Node 24.24.0, Vercel CLI 69.10.0 and the bundled Claude Code runtime are installed.
- SQLite checkpoints live in the bind-mounted `data/` directory.
- 41 local tests pass, including rejection at every gate and resuming a paused gate after reopening SQLite.
- Created Linear team **Software Factory** (`FACT`) and the [software factory project](https://linear.app/sanketf/project/software-factory-158de81370bc).
- Verified all eight required workflow states through the Linear API. Team/project IDs are saved in `.env`.
- Existing services on host port 8000 were left running; this factory uses host port 8001.
- All required credential entries are present. Read-only API checks passed for Anthropic, GitHub, Vercel, Supabase and Linear.
- Created the personal repository [sanketfirodiya/software-factory](https://github.com/sanketfirodiya/software-factory), now public. `origin` points there; `upstream` points to the original repository.

## Remaining

The GitHub token in `.env` can authenticate but lacks permission to create repositories. Before application provisioning, adjust its permissions. Your existing GitHub CLI login was used to create the personal factory repository; that credential was not copied into `.env`.

Complete the Vercel MCP browser login. The Linear webhook/tunnel configuration and Slack delivery still need verification. Follow [GETTING_STARTED.md](GETTING_STARTED.md). The Supabase token's read-only project access is verified; application provisioning and database write permissions are not verified by the health check.

Keep `FACTORY_ENABLED=false` until the first controlled run is wanted. No application ticket, app repository, Vercel app, Supabase app or paid agent session was created during setup.

The setup changes are maintained on `main` in the personal repository. Credentials, OAuth caches, runtime workspaces, logs and SQLite checkpoints are excluded from commits.
