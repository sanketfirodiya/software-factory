"""Exercise the Git credential protocol using a fake token and no network."""

import os
from pathlib import Path
import shlex
import subprocess
import sys

import pytest

HELPER = Path(__file__).resolve().parents[1] / "orchestrator/git_credential.py"


def test_git_can_authenticate_through_helper():
    env = {**os.environ, "GITHUB_TOKEN": "fake-test-token", "GIT_TERMINAL_PROMPT": "0"}
    command = f"{shlex.quote(sys.executable)} {shlex.quote(str(HELPER))}"
    result = subprocess.run(
        ["git", "-c", "credential.helper=", "-c", f"credential.helper={command}",
         "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n", env=env,
        capture_output=True, text=True,
    )
    assert result.returncode == 0
    assert "username=x-access-token" in result.stdout
    assert "password=fake-test-token" in result.stdout


@pytest.mark.parametrize("protocol,host", [
    ("http", "github.com"), ("https", "example.com"),
    ("https", "github.com.example.com"), ("https", "github.com:8443"),
])
def test_helper_never_discloses_token_to_other_destinations(protocol, host):
    result = subprocess.run(
        [sys.executable, str(HELPER), "get"],
        input=f"protocol={protocol}\nhost={host}\n\n",
        env={**os.environ, "GITHUB_TOKEN": "fake-test-token"}, capture_output=True, text=True,
    )
    assert result.stdout == ""
    assert result.stderr == ""


@pytest.mark.parametrize("token", ["", "bad\ncredential=value"])
def test_helper_requires_a_valid_single_line_token(token):
    result = subprocess.run(
        [sys.executable, str(HELPER), "get"],
        input="protocol=https\nhost=github.com\n\n",
        env={**os.environ, "GITHUB_TOKEN": token}, capture_output=True, text=True,
    )
    assert result.stdout == ""


@pytest.mark.parametrize("action", ["store", "erase"])
def test_helper_does_not_persist_credentials(action):
    result = subprocess.run(
        [sys.executable, str(HELPER), action],
        input="protocol=https\nhost=github.com\npassword=fake-test-token\n\n",
        env={**os.environ, "GITHUB_TOKEN": "fake-test-token"}, capture_output=True, text=True,
    )
    assert result.returncode == 0
    assert result.stdout == ""
