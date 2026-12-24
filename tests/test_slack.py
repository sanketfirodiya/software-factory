"""Slack outages must not break runs or disclose webhook credentials in logs."""

import asyncio
import logging

import httpx
import pytest

from orchestrator import slack


@pytest.mark.parametrize("failure", ["server-error", "connection-error"])
def test_slack_failure_is_nonfatal_and_does_not_log_secrets(monkeypatch, caplog, failure):
    secret = "fake-webhook-secret-for-test"
    url = f"https://hooks.slack.com/services/TEST/TEST/{secret}"
    original_client = httpx.AsyncClient

    def respond(request):
        if failure == "connection-error":
            raise httpx.ConnectError(f"Cannot connect to {url}", request=request)
        return httpx.Response(500, text=f"Provider error for {url}")

    monkeypatch.setattr(slack, "SLACK_WEBHOOK_URL", url)
    monkeypatch.setattr(
        slack.httpx, "AsyncClient",
        lambda **kwargs: original_client(transport=httpx.MockTransport(respond), **kwargs),
    )
    caplog.set_level(logging.INFO)
    asyncio.run(slack.post_slack("Test status"))
    assert "Slack" in caplog.text
    assert secret not in caplog.text
    assert url not in caplog.text
