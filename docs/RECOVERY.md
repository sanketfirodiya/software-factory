# Recover a failed development subtask

FACT-1 stopped at subtask 10/13 after the Claude Python SDK rejected a JSON message larger than its default 1,048,576-character transport buffer (the exception says "bytes"). The saved Claude session contained large image Read results. This was a transport failure, not proof that the application code was invalid or that the model context window was full.

The shared `agent_options()` now sets `max_buffer_size` to 16,777,216, configurable with `SDK_MAX_BUFFER_SIZE`. This applies to ordinary roles and direct infrastructure/branch/PR SDK calls. The limit remains bounded. Coding instructions also recommend cropped/viewport screenshots, one large image at a time, and bounded log output.

References: [SDK troubleshooting](https://code.claude.com/docs/en/agent-sdk/troubleshooting#large-tool-calls-and-results), [Python SDK options](https://code.claude.com/docs/en/agent-sdk/python#claudeagentoptions).

## Inspect before retrying

Run commands from the factory directory. With the patched image built, this command only inspects the saved checkpoint and Git checkout:

```bash
docker compose run --rm --no-deps -T factory python -m orchestrator.recover FACT-1
```

It reports the full current Git HEAD, branch, previously completed subtask count, remaining titles, and tracked/untracked changed paths. It does not start Claude, change Linear, or advance the checkpoint.

The planner requires:

- A terminal Blocked checkpoint whose error identifies a failed development subtask.
- A matching subtask index/title in the saved architecture, and matching saved progress when available.
- The expected per-ticket checkout and implementation branch.
- Commits for all earlier subtasks, in the architecture's order. Comments alone do not justify skipping work.

It refuses human-rejected gates, active/waiting workflows, missing earlier commits, and unrelated failures. It does not retry provisioning, PR-helper failures, QA, or deployment.

## Execute a deliberate recovery

Do not use another Linear status transition or a new parent issue to retry this failure. The original run ended, and another parent issue would provision another app.

First finish any other active factory work. Stop the API so there is only one process advancing this ticket:

```bash
docker compose stop factory
```

Start recovery in a one-off container, replacing FULL_SHA_FROM_DRY_RUN with the full HEAD printed by a fresh dry-run:

```bash
docker compose run --rm --no-deps -T factory python -m orchestrator.recover FACT-1 --execute --expect-head FULL_SHA_FROM_DRY_RUN
```

This starts paid agent work and can commit/push app code and update Linear/Slack through the normal pipeline. It:

1. Checks that the expected Git HEAD still matches and that the API is stopped.
2. Backs up SQLite using its backup API, the memory file, audit files, and the application checkout including Git history and untracked/partial files. Reinstallable dependencies/build outputs are omitted.
3. Adds a new checkpoint after the existing history, explicitly clearing the previous error. The ordinary reducer ignores empty strings, so the recovery uses LangGraph's `Overwrite` value to clear that field.
4. Schedules development directly after decomposition, reusing the existing repository and earlier gate approvals. It does not re-run PM, architecture, provisioning, or completed developer subtasks.
5. Starts a fresh Claude session for the interrupted subtask. Its prompt tells it to inspect and preserve partial work; it does not blindly replay the previous session's tool calls.
6. Finishes the remaining subtasks, then follows the usual PR and QA path. It still pauses at Gate 3 for human approval before deployment.

Restart the API after the one-off command exits, even if recovery failed:

```bash
docker compose up -d
docker compose ps
```

Review the actual PR and QA evidence before moving the parent ticket to In Deploy. Linear delivery may have recorded failed webhook attempts while the API was stopped; late events are still subject to the controller's expected-gate checks.

## Backups and limits

Recovery backups live under `data/recovery/FACT-1-TIMESTAMP/` on the host and `/app/data/recovery/` in Docker. They include `factory.db`, `memory.md`, audit records, `workspace.tar.gz`, and a manifest. The directory is private and ignored by Git; the archive can contain application environment files, so keep it private.

No reset, clean, or stash operation is used. Inspect any backup before restoring it; there is no automatic rollback of remote changes.

The new `dev_completed_count` field is saved when the development node returns, including a caught subtask failure. It is not a per-tool or per-subtask checkpoint while that node remains active. A process crash during active work still requires inspection of Git/audit/external effects. Legacy failures such as the original FACT-1 checkpoint derive their count from the recorded failure and verify earlier commits.

Do not edit the checkout or run other agents while recovery is executing. This command checks the branch, HEAD and earlier commits, but cannot prove those commits satisfy their acceptance criteria. Its successful return does not independently certify QA or deployment results.
