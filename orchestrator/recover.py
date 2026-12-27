"""Inspect/retry a terminal development failure; dry-run unless --execute is given.

Run an executing recovery in a one-off container with the API service stopped.
This deliberately supports subtask failures only, never rejected approvals.
"""

import argparse
import asyncio
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess
import tarfile

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Overwrite

from orchestrator.config import AUDIT_DIR, DB_PATH, MEMORY_DIR, PIPELINE_TIMEOUT, WORKSPACE_DIR
from orchestrator.graph import build_graph
from orchestrator.memory import append_memory
from orchestrator.audit import audit_log
from orchestrator.linear import update_linear_state
from orchestrator.pipeline import handle_error, handle_timeout


@dataclass(frozen=True)
class RecoveryPlan:
    ticket_id: str
    workspace: str
    head: str
    branch: str
    completed: int
    total: int
    remaining: list[str]
    dirty_paths: list[str]


def _git(workspace: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(workspace), *args], text=True, stderr=subprocess.PIPE,
    ).strip()


def plan_recovery(snapshot, ticket_id: str, workspace_root: Path = WORKSPACE_DIR) -> RecoveryPlan:
    """Validate the failed checkpoint and earlier commits without changing them."""
    state = snapshot.values
    if not re.fullmatch(r"[A-Z][A-Z0-9]*-\d+", ticket_id):
        raise ValueError("Use a full ticket identifier, e.g. FACT-1")
    if (state.get("ticket_id") != ticket_id or state.get("current_state") != "Blocked"
            or snapshot.next or snapshot.tasks):
        raise ValueError("Recovery requires this ticket's terminal Blocked checkpoint")
    match = re.match(r"^Subtask (\d+)/(\d+) \('(.+)'\) failed:", state.get("error", ""))
    if not match:
        raise ValueError("Only a failed development subtask can be retried; not a rejected gate")
    failed, total, title = int(match[1]), int(match[2]), match[3]
    subtasks = state.get("subtasks", [])
    if not 1 <= failed <= total == len(subtasks) or subtasks[failed - 1]["title"] != title:
        raise ValueError("Failure and saved architecture subtasks disagree")
    completed = failed - 1
    recorded = state.get("dev_completed_count")
    # Older checkpoints have no counter; the newly added channel may read as 0.
    if recorded not in (None, 0, completed):
        raise ValueError("Saved progress disagrees with the failure; inspect before retrying")
    workspace = Path(state.get("workspace_path", "")).resolve()
    if workspace != (workspace_root / ticket_id).resolve() or not (workspace / ".git").is_dir():
        raise ValueError("Checkout is missing or outside the expected ticket workspace")
    branch = _git(workspace, "branch", "--show-current")
    if branch != f"{ticket_id}/implementation":
        raise ValueError("Checkout must be on the ticket's implementation branch")
    # A success comment alone is insufficient evidence for skipping earlier work.
    subjects = _git(workspace, "log", "--reverse", "--format=%s").splitlines()
    position = 0
    for subtask in subtasks[:completed]:
        expected = f"{ticket_id}: {subtask['title']}"
        try:
            position = subjects.index(expected, position) + 1
        except ValueError:
            raise ValueError(f"Earlier subtask commit not found in order: {expected}") from None
    return RecoveryPlan(
        ticket_id, str(workspace), _git(workspace, "rev-parse", "HEAD"), branch,
        completed, total, [s["title"] for s in subtasks[completed:]],
        _git(workspace, "status", "--porcelain=v1").splitlines(),
    )


def require_stopped_api() -> None:
    """Avoid two processes advancing the same ticket while recovering it."""
    for host in ("127.0.0.1", "factory"):
        try:
            connection = socket.create_connection((host, 8000), timeout=1)
        except OSError:
            continue
        connection.close()
        raise ValueError("Stop the factory API and execute recovery in a one-off container")


def backup_recovery(plan: RecoveryPlan, snapshot, db_path: Path) -> Path:
    """Preserve SQLite, memory, audit and tracked/untracked app files before retry."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = db_path.parent / "recovery" / f"{plan.ticket_id}-{stamp}"
    target.mkdir(parents=True, mode=0o700)
    target.chmod(0o700)
    database = target / "factory.db"
    database.touch(mode=0o600)
    with sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True) as source:
        with sqlite3.connect(database) as destination:
            source.backup(destination)
    shutil.copyfile(MEMORY_DIR / f"{plan.ticket_id}.md", target / "memory.md")
    if AUDIT_DIR.exists():
        shutil.copytree(AUDIT_DIR, target / "audit")
    archive_path = target / "workspace.tar.gz"
    archive_path.touch(mode=0o600)

    def include(info):
        omitted = {"node_modules", ".next", ".cache", "test-results", "playwright-report"}
        return None if omitted.intersection(Path(info.name).parts[1:]) else info

    with tarfile.open(archive_path, "w:gz") as archive:
        archive.add(plan.workspace, arcname=plan.ticket_id, filter=include)
    manifest = {**asdict(plan), "checkpoint_config": snapshot.config}
    (target / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return target


async def rearm_development(graph, snapshot, completed: int):
    # The ordinary error reducer ignores empty strings. Overwrite explicitly
    # clears the old error while retaining the original checkpoint history.
    return await graph.aupdate_state(
        snapshot.config,
        {"error": Overwrite(""), "current_state": "In Dev", "dev_completed_count": completed},
        as_node="decompose",  # the next edge leads to dev_parallel, not PM/infra
    )


async def recover(ticket_id: str, execute: bool = False, expect_head: str | None = None) -> int:
    db_path = Path(DB_PATH)
    if not db_path.is_file():
        raise ValueError("Checkpoint database does not exist")
    async with AsyncSqliteSaver.from_conn_string(str(db_path)) as saver:
        graph = build_graph().compile(checkpointer=saver)
        config = {"configurable": {"thread_id": ticket_id}}
        snapshot = await graph.aget_state(config)
        plan = plan_recovery(snapshot, ticket_id)
        print(json.dumps({"mode": "execute" if execute else "dry-run", **asdict(plan)}, indent=2))
        if not execute:
            print("No checkpoint, checkout, Linear status, or agent session changed.")
            return 0
        if expect_head != plan.head:
            raise ValueError("--expect-head must match the full HEAD from a fresh dry-run")
        require_stopped_api()
        backup = backup_recovery(plan, snapshot, db_path)
        print(f"Recovery backup: {backup}", flush=True)
        # Refuse if HEAD or the changed-path list changed during backup.
        # No reset/clean/stash is performed.
        if (plan.head != _git(Path(plan.workspace), "rev-parse", "HEAD")
                or plan.dirty_paths != _git(Path(plan.workspace), "status", "--porcelain=v1").splitlines()):
            raise ValueError("Checkout changed during backup; run a new dry-run")
        resumed_config = await rearm_development(graph, snapshot, plan.completed)
        append_memory(ticket_id, "Recovery", (
            f"Retry development from subtask {plan.completed + 1}/{plan.total}. "
            f"Earlier commits verified; partial files preserved. Backup: {backup}. "
            f"The previous SDK session did not complete; inspect the checkout before editing."
        ))
        audit_log(ticket_id, "development_recovery", f"from={plan.completed + 1} head={plan.head}")
        await update_linear_state(ticket_id, "In Dev")
        try:
            await asyncio.wait_for(graph.ainvoke(None, resumed_config), timeout=PIPELINE_TIMEOUT)
        except asyncio.TimeoutError:
            await handle_timeout(ticket_id)
            return 1
        except Exception as error:
            await handle_error(ticket_id, str(error))
            return 1
        final = await graph.aget_state(config)
        print(json.dumps({"current_state": final.values.get("current_state"), "next": final.next}))
        return 1 if final.values.get("error") else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ticket", help="Parent ticket identifier, e.g. FACT-1")
    parser.add_argument("--execute", action="store_true", help="Back up and resume paid agent work")
    parser.add_argument("--expect-head", help="Full commit SHA from the dry-run; required with --execute")
    args = parser.parse_args()
    try:
        return asyncio.run(recover(args.ticket, args.execute, args.expect_head))
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Recovery refused: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
