"""Slack webhook helper."""

import httpx
from langsmith import traceable

from orchestrator.config import SLACK_WEBHOOK_URL, logger

SAFE_ERROR_CODES = {
    "action_prohibited", "channel_is_archived", "channel_not_found",
    "invalid_payload", "invalid_token", "messages_tab_disabled", "no_active_hooks",
    "no_service", "no_service_id", "no_team", "no_text", "rollup_error",
    "posting_to_general_channel_denied", "team_disabled", "too_many_attachments",
    "user_not_found",
}


@traceable(run_type="tool", name="slack_post")
async def post_slack(message: str) -> None:
    if not SLACK_WEBHOOK_URL:
        logger.warning("SLACK_WEBHOOK_URL not set, skipping: %s", message)
        return
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(SLACK_WEBHOOK_URL, json={"text": message})
        if resp.status_code >= 400:
            code = resp.text.strip()
            detail = code if code in SAFE_ERROR_CODES else "unrecognized_error"
            logger.warning("Slack webhook HTTP %s (%s)", resp.status_code, detail)
    except httpx.HTTPError as e:
        # Never let a Slack outage break the pipeline.
        logger.warning("Slack post failed: %s", type(e).__name__)
