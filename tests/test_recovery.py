"""Offline regression coverage for oversized SDK messages and development recovery."""

import asyncio
import importlib
import json
import sqlite3
import subprocess
import tarfile
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from claude_agent_sdk import ClaudeAgentOptions
from claude_agent_sdk._errors import CLIJSONDecodeError
from claude_agent_sdk._internal.transport.subprocess_cli import SubprocessCLITransport
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from orchestrator import recover, runtime
from orchestrator.nodes import dev


def test_real_sdk_parser_accepts_large_image_sized_message_with_factory_options(monkeypatch):
    monkeypatch.setattr(runtime, "load_mcp_servers", lambda: {})
    payload = {"type": "user", "message": {"content": "x" * (2 * 1024 * 1024)}}
    wire = json.dumps(payload) + "\n"

    async def collect(options):
        async def chunks():
            for offset in range(0, len(wire), 65536):
                yield wire[offset:offset + 65536]
        transport = SubprocessCLITransport("offline test", options)
        transport._process = SimpleNamespace(wait=AsyncMock(return_value=0))
        transport._stdout_stream = chunks()
        transport._version_checked = True
        return [message async for message in transport.read_messages()]

    with pytest.raises(CLIJSONDecodeError, match="maximum buffer size"):
        asyncio.run(collect(ClaudeAgentOptions()))
    assert asyncio.run(collect(runtime.agent_options("/tmp", ["Read"]))) == [payload]
    # The fix remains bounded, rather than disabling the transport guard.
    with pytest.raises(CLIJSONDecodeError, match="maximum buffer size"):
        asyncio.run(collect(ClaudeAgentOptions(max_buffer_size=128)))


@pytest.fixture
def partial_checkout(tmp_path):
    root = tmp_path / "workspace"
    workspace = root / "ENG-1"
    workspace.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "ENG-1/implementation", str(workspace)], check=True)
    (workspace / "first.txt").write_text("completed work")
    subprocess.run(["git", "-C", str(workspace), "add", "first.txt"], check=True)
    subprocess.run([
        "git", "-C", str(workspace), "-c", "commit.gpgsign=false", "-c", "user.name=Factory Test",
        "-c", "user.email=factory@example.invalid", "commit", "-qm", "ENG-1: First",
    ], check=True)
    (workspace / "unfinished.txt").write_text("preserve partial work")
    values = {
        "ticket_id": "ENG-1", "current_state": "Blocked",
        "error": "Subtask 2/3 ('Second') failed: transport error",
        "workspace_path": str(workspace),
        "subtasks": [{"title": title, "description": title} for title in ["First", "Second", "Third"]],
    }
    return root, workspace, SimpleNamespace(values=values, next=(), tasks=())


def test_recovery_plan_preserves_dirty_work_and_requires_completed_commits(partial_checkout):
    root, workspace, snapshot = partial_checkout
    plan = recover.plan_recovery(snapshot, "ENG-1", root)
    assert plan.completed == 1
    assert plan.remaining == ["Second", "Third"]
    assert any("unfinished.txt" in path for path in plan.dirty_paths)
    assert (workspace / "unfinished.txt").read_text() == "preserve partial work"
    snapshot.values["subtasks"][0]["title"] = "Unproven work"
    with pytest.raises(ValueError, match="commit not found"):
        recover.plan_recovery(snapshot, "ENG-1", root)


def test_recovery_rejects_human_rejection_and_active_gate(partial_checkout):
    root, _, snapshot = partial_checkout
    snapshot.values["error"] = "Rejected by human at Gate 2: Architecture Review"
    with pytest.raises(ValueError, match="not a rejected gate"):
        recover.plan_recovery(snapshot, "ENG-1", root)
    snapshot.next = ("gate_2",)
    with pytest.raises(ValueError, match="terminal Blocked"):
        recover.plan_recovery(snapshot, "ENG-1", root)


def test_backup_contains_sqlite_and_untracked_work_without_dependencies(partial_checkout, monkeypatch, tmp_path):
    root, workspace, snapshot = partial_checkout
    snapshot.config = {"configurable": {"thread_id": "ENG-1"}}
    memory_dir = tmp_path / "memory"
    memory_dir.mkdir()
    (memory_dir / "ENG-1.md").write_text("spec and earlier implementation notes")
    monkeypatch.setattr(recover, "MEMORY_DIR", memory_dir)
    monkeypatch.setattr(recover, "AUDIT_DIR", tmp_path / "absent-audit")
    dependencies = workspace / "node_modules"
    dependencies.mkdir()
    (dependencies / "omit.txt").write_text("reinstallable")
    database = tmp_path / "factory.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE evidence (value TEXT)")
        connection.execute("INSERT INTO evidence VALUES ('before retry')")
    plan = recover.plan_recovery(snapshot, "ENG-1", root)
    backup = recover.backup_recovery(plan, snapshot, database)
    with sqlite3.connect(backup / "factory.db") as connection:
        assert connection.execute("SELECT value FROM evidence").fetchone() == ("before retry",)
    with tarfile.open(backup / "workspace.tar.gz") as archive:
        assert archive.extractfile("ENG-1/unfinished.txt").read() == b"preserve partial work"
        assert not any("node_modules" in name for name in archive.getnames())
    assert (backup.stat().st_mode & 0o777) == 0o700
    assert ((backup / "workspace.tar.gz").stat().st_mode & 0o777) == 0o600
    assert recover.plan_recovery(snapshot, "ENG-1", root) == plan


def test_dev_retry_skips_completed_subtasks_and_preserves_failure_progress(monkeypatch):
    import claude_agent_sdk
    calls = []
    async def query(**kwargs):
        yield SimpleNamespace(content=[])
    monkeypatch.setattr(claude_agent_sdk, "query", query)
    monkeypatch.setattr(dev, "agent_options", lambda *a, **kw: None)
    for name in ("comment_on_issue", "update_linear_state", "update_stage_progress", "complete_stage_sub_issue"):
        monkeypatch.setattr(dev, name, AsyncMock())
    monkeypatch.setattr(dev, "audit_log", lambda *a: None)
    monkeypatch.setattr(dev, "append_memory", lambda *a: None)
    fail = True
    async def run_agent(state, skill, section, **kwargs):
        calls.append(kwargs["extra_prompt"])
        if fail:
            raise RuntimeError("transport error")
        return state
    monkeypatch.setattr(dev, "run_agent", run_agent)
    state = {"ticket_id": "ENG-1", "title": "Test", "dev_completed_count": 1,
             "subtasks": [{"title": t, "description": t} for t in ["First", "Second", "Third"]]}
    failed = asyncio.run(dev.dev_parallel(state))
    assert failed["dev_completed_count"] == 1
    assert "Subtask 2/3 ('Second')" in failed["error"]
    fail = False
    calls.clear()
    final = asyncio.run(dev.dev_parallel(state))
    assert len(calls) == 2
    assert "implementing subtask 2 of 3" in calls[0]
    assert "implementing subtask 3 of 3" in calls[1]
    assert final["dev_completed_count"] == 3


def test_sqlite_recovery_clears_error_and_still_waits_for_gate_three(monkeypatch, mem_dir, tmp_path):
    graph_mod = importlib.import_module("orchestrator.graph")
    gates = importlib.import_module("orchestrator.nodes.gates")
    monkeypatch.setattr(gates, "get_issue_id", AsyncMock(return_value=None))
    monkeypatch.setattr(gates, "post_slack", AsyncMock())
    calls = []
    def stub(name):
        async def run(state):
            calls.append(name)
            return {"current_state": name}
        return run
    for name in ("pm_agent", "architect_agent", "decompose", "blocked_handler", "deploy_agent", "done_handler"):
        monkeypatch.setattr(graph_mod, name, stub(name))
    async def qa(state):
        calls.append("qa")
        return {**state, "current_state": "In QA"}
    monkeypatch.setattr(graph_mod, "review_agent", qa)
    monkeypatch.setattr(graph_mod, "test_agent", qa)
    attempts = 0
    async def developer(state):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return {"current_state": "Blocked", "error": "Subtask 2/3 ('Second') failed: transport error",
                    "dev_completed_count": 1}
        assert state["error"] == ""
        assert state["dev_completed_count"] == 1
        return {**state, "current_state": "In QA", "dev_completed_count": 3}
    monkeypatch.setattr(graph_mod, "dev_parallel", developer)

    async def run():
        db = str(tmp_path / "factory.db")
        config = {"configurable": {"thread_id": "ENG-1"}}
        async with AsyncSqliteSaver.from_conn_string(db) as saver:
            graph = graph_mod.build_graph().compile(checkpointer=saver)
            await graph.ainvoke({"ticket_id": "ENG-1", "title": "Test", "error": ""}, config)
            await graph.ainvoke(Command(resume="In Arch"), config)
            await graph.ainvoke(Command(resume="In Dev"), config)
        # Exercise recovery after closing and reopening the real SQLite saver.
        async with AsyncSqliteSaver.from_conn_string(db) as saver:
            graph = graph_mod.build_graph().compile(checkpointer=saver)
            failed = await graph.aget_state(config)
            assert not failed.next
            resumed = await recover.rearm_development(graph, failed, 1)
            await graph.ainvoke(None, resumed)
            paused = await graph.aget_state(config)
            assert paused.values["error"] == ""
            assert paused.values["dev_completed_count"] == 3
            assert paused.next == ("gate_3",)
            assert paused.tasks[0].interrupts
    asyncio.run(run())
    assert calls.count("pm_agent") == calls.count("architect_agent") == calls.count("decompose") == 1
    assert calls.count("qa") == 2
    assert "deploy_agent" not in calls and "done_handler" not in calls
