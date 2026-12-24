"""Linear GraphQL API helpers and sub-issue lifecycle management."""

import json

import httpx
from langsmith import traceable

from orchestrator.config import LINEAR_API_KEY, LINEAR_TEAM_ID, logger
from orchestrator.audit import audit_log

LINEAR_GQL = "https://api.linear.app/graphql"

# Cache: Linear state UUID -> state name
_state_name_cache: dict[str, str] = {}

# Agent stages — one Linear sub-issue is created per stage
AGENT_STAGES = [
    ("Spec", "PM Agent writes a structured spec from the raw ticket"),
    ("Architecture Decision", "Architect Agent produces a technical design and subtask breakdown"),
    ("Implementation", "Dev Agent writes code and opens a PR"),
    ("Code Review", "Review Agent checks correctness, security, and conventions"),
    ("Test Results", "Test Agent writes and runs Jest tests"),
    ("Deploy Log", "Deploy Agent ships to Vercel and verifies health"),
]


# ---------------------------------------------------------------------------
# Low-level GraphQL
# ---------------------------------------------------------------------------


@traceable(run_type="tool", name="linear_gql")
async def _linear_gql(query: str) -> dict:
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                LINEAR_GQL,
                json={"query": query},
                headers={"Authorization": LINEAR_API_KEY},
            )
    except httpx.HTTPError as e:
        logger.warning("Linear request failed: %s", e)
        return {}

    if resp.status_code != 200:
        logger.warning("Linear HTTP %s: %s", resp.status_code, resp.text[:200])
        return {}

    data = resp.json()
    if data.get("errors"):
        # Surface GraphQL-level errors — callers otherwise see an empty result
        # and silently no-op (e.g. a state transition that never happened).
        logger.warning("Linear GraphQL errors: %s", data["errors"])
    return data


# ---------------------------------------------------------------------------
# State helpers
# ---------------------------------------------------------------------------


async def resolve_state_name(state_id: str) -> str | None:
    if state_id in _state_name_cache:
        return _state_name_cache[state_id]
    data = await _linear_gql('{ workflowState(id: "%s") { name } }' % state_id)
    name = data.get("data", {}).get("workflowState", {}).get("name")
    if name:
        _state_name_cache[state_id] = name
    return name


async def _get_state_id(state_name: str) -> str | None:
    data = await _linear_gql(
        '{ workflowStates(filter: { name: { eq: %s }, team: { id: { eq: %s } } }) { nodes { id } } }'
        % (json.dumps(state_name), json.dumps(LINEAR_TEAM_ID))
    )
    nodes = data.get("data", {}).get("workflowStates", {}).get("nodes", [])
    return nodes[0]["id"] if nodes else None


@traceable(run_type="tool", name="linear_update_state")
async def update_linear_state(ticket_id: str, state_name: str) -> None:
    state_uuid = await _get_state_id(state_name)
    if not state_uuid:
        audit_log(ticket_id, "linear_update_failed", f"State '{state_name}' not found")
        return
    issue = await get_issue_id(ticket_id)
    if not issue:
        return
    await _linear_gql(
        'mutation { issueUpdate(id: "%s", input: { stateId: "%s" }) { success } }'
        % (issue["id"], state_uuid)
    )
    audit_log(ticket_id, "linear_state_update", state_name)


# ---------------------------------------------------------------------------
# Issue helpers
# ---------------------------------------------------------------------------


async def get_issue_id(ticket_id: str) -> dict | None:
    """Resolve an exact issue identifier or UUID; support every team prefix."""
    data = await _linear_gql(
        '{ issue(id: %s) { id identifier team { id } } }' % json.dumps(ticket_id)
    )
    return data.get("data", {}).get("issue")



@traceable(run_type="tool", name="linear_create_sub_issue")
async def create_sub_issue(
    parent_id: str, team_id: str, title: str, description: str
) -> str | None:
    """Create a Linear sub-issue under a parent. Returns the new issue identifier."""
    safe_title = title.replace('"', '\\"')
    safe_desc = description.replace('"', '\\"').replace("\n", "\\n")
    query = (
        'mutation { issueCreate(input: { '
        'parentId: "%s", teamId: "%s", title: "%s", description: "%s" '
        '}) { success issue { id identifier } } }'
        % (parent_id, team_id, safe_title, safe_desc)
    )
    data = await _linear_gql(query)
    issue = data.get("data", {}).get("issueCreate", {}).get("issue", {})
    return issue.get("identifier")


@traceable(run_type="tool", name="linear_comment")
async def comment_on_issue(issue_id: str, body: str) -> None:
    """Post a comment on a Linear issue."""
    safe_body = body.replace('"', '\\"').replace("\n", "\\n")
    await _linear_gql(
        'mutation { commentCreate(input: { issueId: "%s", body: "%s" }) { success } }'
        % (issue_id, safe_body)
    )


# ---------------------------------------------------------------------------
# Sub-issue-per-agent lifecycle
# ---------------------------------------------------------------------------


@traceable(run_type="chain", name="ensure_stage_sub_issues")
async def ensure_stage_sub_issues(ticket_id: str) -> dict[str, str]:
    """Create one sub-issue per agent stage. Returns {stage_name: sub_issue_identifier}.

    Idempotent — if sub-issues already exist (checked by title prefix), skips creation.
    """
    issue_info = await get_issue_id(ticket_id)
    if not issue_info:
        logger.warning("Could not resolve %s to create stage sub-issues", ticket_id)
        return {}

    parent_id = issue_info["id"]
    team_id = issue_info.get("team", {}).get("id", "")
    if not team_id:
        return {}

    # Check for existing sub-issues to make this idempotent
    data = await _linear_gql(
        '{ issue(id: "%s") { children { nodes { identifier title } } } }' % parent_id
    )
    existing = data.get("data", {}).get("issue", {}).get("children", {}).get("nodes", [])
    existing_titles = {node["title"] for node in existing}

    mapping: dict[str, str] = {}
    for stage_name, stage_desc in AGENT_STAGES:
        sub_title = f"[{stage_name}] {ticket_id}"
        # Skip if already exists
        if sub_title in existing_titles:
            for node in existing:
                if node["title"] == sub_title:
                    mapping[stage_name] = node["identifier"]
            continue
        sub_id = await create_sub_issue(parent_id, team_id, sub_title, stage_desc)
        if sub_id:
            mapping[stage_name] = sub_id
            audit_log(ticket_id, "stage_sub_issue_created", f"{stage_name} -> {sub_id}")

    # Post a summary comment on the parent
    if mapping:
        lines = [
            "⚪ **Pipeline started.**\n",
            "This ticket will be built automatically through 6 stages, "
            "with 3 human approval gates. Each stage has its own sub-issue "
            "for detailed tracking.\n",
            "**Stages:**",
        ]
        for stage_name, sub_id in mapping.items():
            lines.append(f"- [ ] **{stage_name}** ({sub_id})")
        await comment_on_issue(parent_id, "\n".join(lines))

    audit_log(ticket_id, "stage_sub_issues_ready", f"{len(mapping)} stages")
    return mapping


@traceable(run_type="tool", name="complete_stage_sub_issue")
async def complete_stage_sub_issue(ticket_id: str, stage_name: str, sub_issue_id: str) -> None:
    """Mark a stage sub-issue as Done."""
    # Resolve the sub-issue's internal ID from its identifier
    issue = await get_issue_id(sub_issue_id)
    if not issue:
        return
    sub_uuid = issue["id"]

    # Move to Done
    done_id = await _get_state_id("Done")
    if done_id:
        await _linear_gql(
            'mutation { issueUpdate(id: "%s", input: { stateId: "%s" }) { success } }'
            % (sub_uuid, done_id)
        )

    audit_log(ticket_id, "stage_complete", f"{stage_name} ({sub_issue_id})")


@traceable(run_type="tool", name="update_stage_progress")
async def update_stage_progress(
    ticket_id: str, stage_name: str, sub_issue_id: str, message: str
) -> None:
    """Post a progress update as a comment on a stage sub-issue."""
    issue = await get_issue_id(sub_issue_id)
    if not issue:
        return
    await comment_on_issue(issue["id"], message)
    audit_log(ticket_id, f"stage_progress:{stage_name}", message[:100])
