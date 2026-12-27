"""Explicit MCP configuration shared by every Claude Code session."""

import json
import os
import re
from pathlib import Path

from orchestrator.config import MCP_CONFIG_PATH, SDK_MAX_BUFFER_SIZE


def load_mcp_servers() -> dict:
    def expand(value):
        if isinstance(value, dict):
            return {key: expand(item) for key, item in value.items()}
        if isinstance(value, list):
            return [expand(item) for item in value]
        if isinstance(value, str):
            def replace(match):
                name = match.group(1)
                result = os.environ.get(name, "")
                if not result:
                    raise ValueError(f"Missing MCP credential: {name}")
                return result
            return re.sub(r"\$\{([A-Z_][A-Z_0-9]*)\}", replace, value)
        return value

    servers = expand(json.loads(MCP_CONFIG_PATH.read_text())["mcpServers"])
    servers["vercel"].setdefault("env", {})["MCP_REMOTE_CONFIG_DIR"] = str(
        Path(os.getenv("MCP_REMOTE_CONFIG_DIR", "data/mcp-auth")).resolve()
    )
    return servers


def agent_options(workspace: str, allowed_tools: list[str]):
    from claude_agent_sdk import ClaudeAgentOptions

    return ClaudeAgentOptions(
        cwd=workspace,
        permission_mode="bypassPermissions",
        allowed_tools=allowed_tools,
        mcp_servers=load_mcp_servers(),
        setting_sources=[],
        max_buffer_size=SDK_MAX_BUFFER_SIZE,
    )


def check_result(message) -> None:
    """An SDK error result must not be recorded as a completed stage."""
    if getattr(message, "is_error", False):
        raise RuntimeError("Claude agent session failed; check its output and credentials")
