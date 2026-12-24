"""Setup checks. Never displays credentials or creates remote resources."""

import argparse
import asyncio
import os
import sys

import httpx

from orchestrator import config
from orchestrator.runtime import load_mcp_servers

REQUIRED = (
    "ANTHROPIC_API_KEY", "LINEAR_API_KEY", "LINEAR_WEBHOOK_SECRET",
    "LINEAR_TEAM_ID", "LINEAR_PROJECT_ID", "GITHUB_TOKEN", "GITHUB_ORG",
    "VERCEL_TOKEN", "SUPABASE_TOKEN", "SLACK_WEBHOOK_URL",
    "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL",
)
STATES = {"Backlog", "In Spec", "In Arch", "In Dev", "In QA", "In Deploy", "Done", "Blocked"}


async def linear_ids() -> int:
    """List nonsecret IDs needed to scope this factory, without creating anything."""
    key = os.getenv("LINEAR_API_KEY", "")
    if not key:
        print("Set LINEAR_API_KEY in .env first.")
        return 1
    query = '''query {
        teams(first: 100) { nodes { id name key } }
        projects(first: 100) { nodes { id name teams { nodes { name } } } }
    }'''
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                "https://api.linear.app/graphql",
                headers={"Authorization": key}, json={"query": query},
            )
        payload = response.json()
        if not response.is_success or payload.get("errors"):
            print("Could not list Linear IDs; verify the key and its team permissions.")
            return 1
        for team in payload["data"]["teams"]["nodes"]:
            print(f"TEAM {team['name']} ({team['key']}): {team['id']}")
        for project in payload["data"]["projects"]["nodes"]:
            names = ", ".join(team["name"] for team in project["teams"]["nodes"])
            print(f"PROJECT {project['name']} [{names}]: {project['id']}")
        print("Listed up to 100 teams/projects. Copy the intended UUIDs to .env.")
        return 0
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        print("Could not list Linear IDs; check connectivity and API access.")
        return 1


async def online_checks() -> bool:
    checks = [
        ("Anthropic", "https://api.anthropic.com/v1/models",
         {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"}),
        ("GitHub", "https://api.github.com/user",
         {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"}),
        ("Vercel", "https://api.vercel.com/v2/user",
         {"Authorization": f"Bearer {os.environ['VERCEL_TOKEN']}"}),
        ("Supabase", "https://api.supabase.com/v1/projects",
         {"Authorization": f"Bearer {os.environ['SUPABASE_TOKEN']}"}),
    ]
    passed = True
    async with httpx.AsyncClient(timeout=20) as client:
        for label, url, headers in checks:
            try:
                response = await client.get(url, headers=headers)
                ok = response.is_success
                print(f"{'OK' if ok else 'FAIL'} {label}: HTTP {response.status_code}")
                passed &= ok
            except httpx.HTTPError:
                print(f"FAIL {label}: connection failed")
                passed = False

        query = '''query($team: String!, $project: String!) {
            team(id: $team) { states { nodes { name } } }
            project(id: $project) { id teams { nodes { id } } }
        }'''
        try:
            response = await client.post(
                "https://api.linear.app/graphql",
                headers={"Authorization": os.environ["LINEAR_API_KEY"]},
                json={"query": query, "variables": {
                    "team": config.LINEAR_TEAM_ID, "project": config.LINEAR_PROJECT_ID,
                }},
            )
            payload = response.json()
            data = payload.get("data") or {}
            team, project = data.get("team"), data.get("project")
            actual = {n["name"] for n in team["states"]["nodes"]} if team else set()
            missing = STATES - actual
            project_teams = {n["id"] for n in project["teams"]["nodes"]} if project else set()
            ok = response.is_success and not payload.get("errors") and not missing and config.LINEAR_TEAM_ID in project_teams
            print(f"{'OK' if ok else 'FAIL'} Linear: team, project and workflow states")
            if team and missing:
                print("  Missing states: " + ", ".join(sorted(missing)))
            passed &= ok
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            print("FAIL Linear: could not validate configuration")
            passed = False
    print("NOT CHECKED Slack delivery: this command does not post messages")
    print("NOT CHECKED MCP sessions: these checks validate service APIs only")
    return passed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="Read-only credential and Linear checks")
    parser.add_argument("--linear-ids", action="store_true", help="List Linear team/project IDs using only LINEAR_API_KEY")
    args = parser.parse_args()
    if args.linear_ids:
        return asyncio.run(linear_ids())
    missing = []
    for name in REQUIRED:
        present = bool(os.getenv(name, "").strip())
        print(f"{'SET' if present else 'MISSING'} {name}")
        if not present:
            missing.append(name)
    print(f"Ticket processing: {'enabled' if config.FACTORY_ENABLED else 'disabled'}")
    if missing:
        print("Complete the local .env file, then run this command again.")
        return 1
    load_mcp_servers()
    print("OK MCP configuration resolves without missing variables")
    if args.online:
        return 0 if asyncio.run(online_checks()) else 1
    print("Credentials are present; their validity has not been checked. Use --online.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
