"""FastAPI app — webhook endpoint and health check."""

import hmac
import json
import hashlib
from pathlib import Path

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, BackgroundTasks, HTTPException
from langsmith import traceable
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from orchestrator.config import (
    DB_PATH, LINEAR_WEBHOOK_SECRET, LINEAR_TEAM_ID, LINEAR_PROJECT_ID,
    FACTORY_ENABLED, logger,
)
from orchestrator.state import TRIGGER_STATES
from orchestrator.audit import audit_log
from orchestrator.memory import init_memory
from orchestrator.linear import resolve_state_name, get_issue_id
from orchestrator.graph import build_graph
from orchestrator import pipeline
from orchestrator.dashboard import router as dashboard_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(DB_PATH) as checkpointer:
        builder = build_graph()
        pipeline.graph = builder.compile(checkpointer=checkpointer)
        logger.info("Factory orchestrator started, graph compiled with SQLite checkpointer")
        yield


app = FastAPI(title="Software Factory", lifespan=lifespan)

# Read-only Mission Control dashboard (GET /, /api/state, /api/ticket/{id}, /api/events)
app.include_router(dashboard_router)


@app.get("/health")
async def health():
    return {"status": "ok"}


@traceable(run_type="chain", name="webhook_linear")
@app.post("/webhook/linear")
async def webhook_linear(request: Request, background_tasks: BackgroundTasks):
    if not FACTORY_ENABLED:
        raise HTTPException(status_code=503, detail="factory disabled; finish setup first")
    if not LINEAR_WEBHOOK_SECRET or not LINEAR_TEAM_ID or not LINEAR_PROJECT_ID:
        raise HTTPException(status_code=503, detail="webhook scope or secret is not configured")
    body = await request.body()

    # Verify the payload actually came from Linear (HMAC-SHA256 of the raw body).
    if LINEAR_WEBHOOK_SECRET:
        signature = request.headers.get("linear-signature", "")
        expected = hmac.new(
            LINEAR_WEBHOOK_SECRET.encode(), body, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            logger.warning("Rejected webhook: bad or missing Linear-Signature")
            raise HTTPException(status_code=401, detail="invalid signature")

    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="invalid JSON body")

    # Only process issue state changes
    if payload.get("type") != "Issue" or payload.get("action") != "update":
        return {"ok": True, "skipped": True}

    data = payload.get("data", {})
    # Comments and the factory's own progress updates must not resume gates.
    if "stateId" not in payload.get("updatedFrom", {}):
        return {"ok": True, "skipped": True}
    if (data.get("teamId") != LINEAR_TEAM_ID
            or data.get("projectId") != LINEAR_PROJECT_ID
            or data.get("parentId")):
        return {"ok": True, "skipped": True}
    state_id = data.get("stateId")
    if not state_id:
        return {"ok": True, "skipped": True}

    # Resolve the Linear state name from UUID
    state_name = await resolve_state_name(state_id)
    if not state_name or state_name not in TRIGGER_STATES:
        return {"ok": True, "skipped": True, "state": state_name}

    # Extract ticket info
    # Query the UUID to get the real team identifier (e.g. ENG-42).
    issue = await get_issue_id(data.get("id", ""))
    if not issue or not issue.get("identifier"):
        raise HTTPException(status_code=502, detail="could not resolve Linear issue")
    ticket_id = issue["identifier"]
    title = data.get("title", "Untitled")

    audit_log(ticket_id, "webhook_received", f"{state_name} (stateId={state_id})")

    # Initialize memory file if this is a new ticket
    init_memory(ticket_id, title)

    # Run the pipeline in the background so the webhook returns immediately
    background_tasks.add_task(pipeline.run_pipeline, ticket_id, title, state_name)

    return {"ok": True, "ticket": ticket_id, "state": state_name}
