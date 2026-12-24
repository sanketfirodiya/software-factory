"""Regression checks for setup, ticket scope and human approvals (no APIs)."""

import asyncio
import hashlib
import hmac
import importlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from orchestrator import memory, pipeline, runtime
from orchestrator import linear


@pytest.mark.parametrize("rejected_gate", [1, 2, 3])
def test_gate_rejection_stops_downstream_work(monkeypatch, mem_dir, rejected_gate):
    graph_mod = importlib.import_module("orchestrator.graph")
    gates = importlib.import_module("orchestrator.nodes.gates")
    monkeypatch.setattr(gates, "get_issue_id", AsyncMock(return_value=None))
    monkeypatch.setattr(gates, "post_slack", AsyncMock())
    visited = []

    def stub(name):
        async def run(state):
            visited.append(name)
            return {"current_state": name}
        return run

    for name in ("pm_agent", "architect_agent", "decompose", "dev_parallel",
                 "review_agent", "test_agent", "deploy_agent", "done_handler", "blocked_handler"):
        monkeypatch.setattr(graph_mod, name, stub(name))

    async def run():
        graph = graph_mod.build_graph().compile(checkpointer=InMemorySaver())
        config = {"configurable": {"thread_id": "ENG-1"}}
        memory.init_memory("ENG-1", "Factory test")
        await graph.ainvoke({"ticket_id": "ENG-1", "title": "Factory test", "error": ""}, config)
        approvals = ["In Arch", "In Dev"]
        for approval in approvals[:rejected_gate - 1]:
            await graph.ainvoke(Command(resume=approval), config)
        await graph.ainvoke(Command(resume="Blocked"), config)

    asyncio.run(run())
    assert visited[-1] == "blocked_handler"
    assert "deploy_agent" not in visited
    assert "done_handler" not in visited
    if rejected_gate == 1:
        assert "architect_agent" not in visited
    if rejected_gate == 2:
        assert "dev_parallel" not in visited


def test_paused_gate_resumes_after_sqlite_restart(monkeypatch, mem_dir, tmp_path):
    graph_mod = importlib.import_module("orchestrator.graph")
    gates = importlib.import_module("orchestrator.nodes.gates")
    monkeypatch.setattr(gates, "get_issue_id", AsyncMock(return_value=None))
    monkeypatch.setattr(gates, "post_slack", AsyncMock())
    monkeypatch.setattr(pipeline, "audit_log", lambda *a: None)
    provision = AsyncMock()
    monkeypatch.setattr(pipeline, "create_app_infra", provision)
    visited = []

    def stub(name):
        async def run(state):
            visited.append(name)
            return {"current_state": name}
        return run

    for name in ("pm_agent", "architect_agent", "blocked_handler"):
        monkeypatch.setattr(graph_mod, name, stub(name))

    async def run():
        db = str(tmp_path / "factory.db")
        config = {"configurable": {"thread_id": "ENG-7"}}
        memory.init_memory("ENG-7", "Restart test")
        async with AsyncSqliteSaver.from_conn_string(db) as saver:
            graph = graph_mod.build_graph().compile(checkpointer=saver)
            await graph.ainvoke({"ticket_id": "ENG-7", "title": "Restart test", "error": ""}, config)
        async with AsyncSqliteSaver.from_conn_string(db) as saver:
            restored = graph_mod.build_graph().compile(checkpointer=saver)
            monkeypatch.setattr(pipeline, "graph", restored)
            snapshot = await restored.aget_state(config)
            assert snapshot.tasks[0].name == "gate_1"
            assert snapshot.tasks[0].interrupts
            await pipeline.run_pipeline("ENG-7", "Restart test", "In Arch")
            snapshot = await restored.aget_state(config)
            assert snapshot.tasks[0].name == "gate_2"
            await pipeline.run_pipeline("ENG-7", "Restart test", "Blocked")

    asyncio.run(run())
    assert visited == ["pm_agent", "architect_agent", "blocked_handler"]
    provision.assert_not_awaited()


@pytest.mark.parametrize("state,existing", [
    ("In Spec", SimpleNamespace(values={"ticket_id": "ENG-1"}, tasks=())),
    ("In Deploy", SimpleNamespace(values={"ticket_id": "ENG-1"}, tasks=(
        SimpleNamespace(name="gate_1", interrupts=(object(),)),))),
    ("Blocked", SimpleNamespace(values={}, tasks=())),
])
def test_unexpected_events_never_start_or_approve(monkeypatch, state, existing):
    graph = SimpleNamespace(aget_state=AsyncMock(return_value=existing), ainvoke=AsyncMock())
    provision = AsyncMock()
    monkeypatch.setattr(pipeline, "graph", graph)
    monkeypatch.setattr(pipeline, "create_app_infra", provision)
    monkeypatch.setattr(pipeline, "audit_log", lambda *a: None)
    asyncio.run(pipeline.run_pipeline("ENG-1", "Test", state))
    graph.ainvoke.assert_not_awaited()
    provision.assert_not_awaited()


@pytest.fixture
def webhook(monkeypatch):
    api = importlib.import_module("orchestrator.api")
    monkeypatch.setattr(api, "FACTORY_ENABLED", True)
    monkeypatch.setattr(api, "LINEAR_WEBHOOK_SECRET", "test-only-secret")
    monkeypatch.setattr(api, "LINEAR_TEAM_ID", "team-1")
    monkeypatch.setattr(api, "LINEAR_PROJECT_ID", "project-1")
    monkeypatch.setattr(api, "resolve_state_name", AsyncMock(return_value="In Spec"))
    monkeypatch.setattr(api, "get_issue_id", AsyncMock(return_value={"identifier": "ENG-42"}))
    monkeypatch.setattr(api, "audit_log", lambda *a: None)
    monkeypatch.setattr(api, "init_memory", lambda *a: None)
    run = AsyncMock()
    monkeypatch.setattr(pipeline, "run_pipeline", run)
    payload = {"type": "Issue", "action": "update", "updatedFrom": {"stateId": "old"},
               "data": {"id": "issue-uuid", "number": 42, "title": "Test", "stateId": "new",
                        "teamId": "team-1", "projectId": "project-1", "parentId": None}}
    return api, TestClient(api.app), payload, run


def send_webhook(client, payload, signature=None):
    body = json.dumps(payload).encode()
    signature = signature or hmac.new(b"test-only-secret", body, hashlib.sha256).hexdigest()
    return client.post("/webhook/linear", content=body, headers={"linear-signature": signature})


def test_webhook_preserves_real_team_prefix(webhook):
    _, client, payload, run = webhook
    response = send_webhook(client, payload)
    assert response.status_code == 200
    assert response.json()["ticket"] == "ENG-42"
    run.assert_awaited_once_with("ENG-42", "Test", "In Spec")


@pytest.mark.parametrize("change", ["other-team", "other-project", "child", "comment"])
def test_webhook_ignores_unrelated_work(webhook, change):
    _, client, payload, run = webhook
    if change == "other-team":
        payload["data"]["teamId"] = "another-team"
    elif change == "other-project":
        payload["data"]["projectId"] = "another-project"
    elif change == "child":
        payload["data"]["parentId"] = "parent-uuid"
    else:
        payload["updatedFrom"] = {"description": "old text"}
    assert send_webhook(client, payload).json()["skipped"]
    run.assert_not_awaited()


def test_webhook_disabled_until_setup_finished(webhook, monkeypatch):
    api, client, payload, run = webhook
    monkeypatch.setattr(api, "FACTORY_ENABLED", False)
    assert send_webhook(client, payload).status_code == 503
    run.assert_not_awaited()


def test_webhook_rejects_invalid_signature(webhook):
    _, client, payload, run = webhook
    assert send_webhook(client, payload, "invalid").status_code == 401
    run.assert_not_awaited()


def test_mcp_credentials_expand_and_missing_credentials_fail(monkeypatch):
    for name in ("LINEAR_API_KEY", "GITHUB_TOKEN", "SUPABASE_TOKEN"):
        monkeypatch.setenv(name, "test-value")
    servers = runtime.load_mcp_servers()
    assert servers["linear"]["headers"]["Authorization"] == "Bearer test-value"
    assert servers["vercel"]["command"] == "npx"
    monkeypatch.delenv("GITHUB_TOKEN")
    with pytest.raises(ValueError, match="GITHUB_TOKEN"):
        runtime.load_mcp_servers()


def test_agent_failure_is_not_success():
    with pytest.raises(RuntimeError):
        runtime.check_result(SimpleNamespace(is_error=True))


def test_linear_uses_exact_identifier(monkeypatch):
    gql = AsyncMock(return_value={"data": {"issue": {"id": "uuid", "identifier": "ENG-42"}}})
    monkeypatch.setattr(linear, "_linear_gql", gql)
    assert asyncio.run(linear.get_issue_id("ENG-42"))["id"] == "uuid"
    assert 'issue(id: "ENG-42")' in gql.call_args.args[0]
