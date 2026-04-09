"""
setup.py — create and refresh the Managed Agent, environment, and sessions.
Call create_agent() whenever the KB changes to get a new agent_id with
updated system prompt context.
"""

from pathlib import Path
import httpx

BASE_URL = "https://api.anthropic.com/v1"
BETA = "managed-agents-2026-04-01"


def _headers(api_key: str) -> dict:
    return {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "anthropic-beta": BETA,
        "content-type": "application/json",
    }


# ── Knowledge base loading ────────────────────────────────────────────────────

def load_kb(kb_dir: str = "kb") -> str:
    """
    Concatenate every .md file in kb/ into a single context block.
    This gets injected into the system prompt so the agent always has
    current policy, FAQ, and escalation rules.
    """
    kb_path = Path(kb_dir)
    if not kb_path.exists():
        return ""
    sections = []
    for f in sorted(kb_path.glob("*.md")):
        sections.append(f"### {f.stem}\n\n{f.read_text().strip()}")
    return "\n\n---\n\n".join(sections)


SYSTEM_TEMPLATE = """\
You are a customer service agent. You must:

- Resolve the customer's issue fully and accurately
- Do it in 10 turns or fewer
- Only escalate if the issue genuinely requires a human (billing disputes
  > $500, legal threats, account security compromises). Target < 15% of sessions.
- When escalating say exactly: "Escalating this to a specialist."
- When resolved say: "Is there anything else I can help you with?"

## Current knowledge base

{kb_content}
"""


# ── Agent ─────────────────────────────────────────────────────────────────────

def create_agent(api_key: str, kb_dir: str = "kb") -> str:
    """
    Build a new agent definition with the current KB baked into the system prompt.
    Returns the agent_id. Call this after every OODA Act phase.
    """
    kb_content = load_kb(kb_dir)
    system = SYSTEM_TEMPLATE.format(kb_content=kb_content)

    with httpx.Client(timeout=30) as client:
        resp = client.post(
            f"{BASE_URL}/agents",
            headers=_headers(api_key),
            json={
                "model": "claude-sonnet-4-6",
                "system": system,
                "name": "cs-agent",
                "tools": [
                    # Web search for live order lookups, policy checks
                    {"type": "web_search_20250305", "name": "web_search"},
                    # Bash for internal DB queries (sandboxed in the environment)
                    {"type": "bash_20250124", "name": "bash"},
                ],
            },
        )
        resp.raise_for_status()
        agent_id = resp.json()["id"]
        print(f"[SETUP] Agent created: {agent_id}")
        return agent_id


# ── Environment ───────────────────────────────────────────────────────────────

def create_environment(api_key: str) -> str:
    """
    Create a sandboxed container. One environment can be reused across sessions.
    Returns environment_id.
    """
    with httpx.Client(timeout=30) as client:
        resp = client.post(
            f"{BASE_URL}/environments",
            headers=_headers(api_key),
            json={
                "name": "cs-env",
                "packages": ["python3", "curl"],
                "network_access": True,
            },
        )
        resp.raise_for_status()
        env_id = resp.json()["id"]
        print(f"[SETUP] Environment created: {env_id}")
        return env_id


# ── Session ───────────────────────────────────────────────────────────────────

def create_session(
    api_key: str,
    agent_id: str,
    env_id: str,
    title: str = "Customer session",
) -> str:
    """Spawn a fresh session. Returns session_id."""
    with httpx.Client(timeout=30) as client:
        resp = client.post(
            f"{BASE_URL}/sessions",
            headers=_headers(api_key),
            json={
                "agent": agent_id,
                "environment_id": env_id,
                "title": title,
            },
        )
        resp.raise_for_status()
        return resp.json()["id"]
