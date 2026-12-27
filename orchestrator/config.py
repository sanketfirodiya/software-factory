"""Factory-wide configuration: env vars, paths, constants."""

import os
import logging
from pathlib import Path

from dotenv import load_dotenv

# This factory's credential file takes precedence over unrelated shell tokens.
load_dotenv(override=True)

# Directories
MEMORY_DIR = Path("memory")
AUDIT_DIR = Path("audit")
TEMPLATE_PATH = MEMORY_DIR / "_template.md"
SKILLS_DIR = Path(".claude/skills")
DB_PATH = os.getenv("DB_PATH", "data/factory.db")
MCP_CONFIG_PATH = Path(__file__).resolve().parent.parent / ".claude/settings.json"

# API keys and secrets
LINEAR_API_KEY = os.getenv("LINEAR_API_KEY", "")
LINEAR_WEBHOOK_SECRET = os.getenv("LINEAR_WEBHOOK_SECRET", "")
SLACK_WEBHOOK_URL = os.getenv("SLACK_WEBHOOK_URL", "")

GITHUB_ORG = os.getenv("GITHUB_ORG", "")
WORKSPACE_DIR = Path(os.getenv("WORKSPACE_DIR", "./workspace")).resolve()
LINEAR_TEAM_ID = os.getenv("LINEAR_TEAM_ID", "")
LINEAR_PROJECT_ID = os.getenv("LINEAR_PROJECT_ID", "")
FACTORY_ENABLED = os.getenv("FACTORY_ENABLED", "false").lower() == "true"

# Timeouts
AGENT_TIMEOUT = 1800  # 30 minutes — per individual agent session
PIPELINE_TIMEOUT = 4 * 60 * 60  # 4 hours — overall safety cap for a graph run/
                                # segment, which may run many agents (decompose +
                                # N dev subtasks + review + test). Must sit well
                                # above a single AGENT_TIMEOUT.

# Limit one CLI message, not the model's context window. Image tool results can
# exceed the SDK default of 1,048,576. The SDK measures characters even though
# its exception currently labels the limit as bytes.
SDK_MAX_BUFFER_SIZE = int(os.getenv("SDK_MAX_BUFFER_SIZE", str(16 * 1024 * 1024)))
if SDK_MAX_BUFFER_SIZE <= 0:
    raise ValueError("SDK_MAX_BUFFER_SIZE must be a positive integer")

# Logging
logger = logging.getLogger("factory")
logging.basicConfig(level=logging.INFO)
# Request URLs can contain credentials (notably Slack incoming webhooks).
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)
