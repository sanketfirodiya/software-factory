"""LangGraph state schema and Linear state mapping."""

from typing import TypedDict, Annotated


def _last(a: str, b: str) -> str:
    """Reducer: keep the last non-empty value. Allows parallel branches to merge."""
    return b if b else a


def _last_list(a: list, b: list) -> list:
    """Reducer: keep the last non-empty list."""
    return b if b else a


def _last_dict(a: dict, b: dict) -> dict:
    """Reducer: keep the last non-empty dict."""
    return b if b else a


def _max_count(a: int, b: int) -> int:
    """Keep monotonic development progress when parallel QA branches merge."""
    return max(a, b)


class FactoryState(TypedDict):
    ticket_id: Annotated[str, _last]
    title: Annotated[str, _last]
    current_state: Annotated[str, _last]
    error: Annotated[str, _last]
    parent_issue_id: Annotated[str, _last]
    subtasks: Annotated[list[dict], _last_list]
    stage_sub_issues: Annotated[dict[str, str], _last_dict]
    repo_name: Annotated[str, _last]       # e.g. "ashtilawat/my-cool-app"
    workspace_path: Annotated[str, _last]  # e.g. "/app/workspace/LIN-42"
    # Monotonic count; review/test branches may both carry the same value.
    dev_completed_count: Annotated[int, _max_count]


# Linear states that start or resume the pipeline.
#
# The graph is linear and always enters at `pm_agent`; these states do NOT
# select a graph node. Moving a ticket into "In Spec" starts a new run. The
# approval targets and Blocked resume a waiting gate. Moving into one
# resumes the interrupted graph at the corresponding gate (see nodes/gates.py
# and pipeline.run_pipeline's resume branch). Any other state is ignored.
TRIGGER_STATES: frozenset[str] = frozenset(
    {"In Spec", "In Arch", "In Dev", "In Deploy", "Blocked"}
)
