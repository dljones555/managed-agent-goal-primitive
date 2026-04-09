"""
session.py — create and drive Managed Agent sessions.
Uses the Anthropic Managed Agents REST API with SSE event streaming.
"""

import json
import asyncio
from datetime import datetime
import httpx

from metrics import SessionMetrics

BASE_URL = "https://api.anthropic.com/v1"
BETA = "managed-agents-2026-04-01"

# Phrases the agent emits when it decides to escalate.
# Deterministic string match — no LLM re-evaluation needed.
ESCALATION_SIGNALS = [
    "escalating this to a specialist",
    "transferring you to",
    "human agent will",
    "i'll connect you with",
]


def _headers(api_key: str) -> dict:
    return {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "anthropic-beta": BETA,
        "content-type": "application/json",
    }


async def _send_event(session_id: str, api_key: str, event: dict) -> dict:
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            f"{BASE_URL}/sessions/{session_id}/events",
            headers=_headers(api_key),
            json={"events": [event]},
        )
        resp.raise_for_status()
        return resp.json()


async def _stream_events(session_id: str, api_key: str):
    """Yield parsed SSE event dicts from the session stream."""
    url = f"{BASE_URL}/sessions/{session_id}/events/stream"
    async with httpx.AsyncClient(timeout=None) as client:
        async with client.stream("GET", url, headers=_headers(api_key)) as resp:
            resp.raise_for_status()
            async for raw_line in resp.aiter_lines():
                if not raw_line.startswith("data: "):
                    continue
                payload = raw_line[6:].strip()
                if payload == "[DONE]":
                    return
                try:
                    yield json.loads(payload)
                except json.JSONDecodeError:
                    continue


async def run_session(
    session_id: str,
    api_key: str,
    initial_message: str,
    *,
    max_wait_turns: int = 20,
) -> SessionMetrics:
    """
    Send the opening customer message, then stream events until the session
    goes idle. Collect turn count, transcript, and escalation flag along the way.

    csat_score / nps_score are left None — they come from the post-session
    survey webhook and get merged in before the gate runs.
    """
    transcript: list[dict] = []
    turn_count = 0
    escalated = False
    escalation_reason: str | None = None

    # Open with the customer's message
    await _send_event(session_id, api_key, {
        "type": "user.message",
        "content": initial_message,
    })
    transcript.append({"role": "user", "content": initial_message, "turn": 0})

    async for event in _stream_events(session_id, api_key):
        etype = event.get("type", "")

        # ── Agent text response ───────────────────────────────────────────
        if etype == "agent.message":
            turn_count += 1
            content = event.get("content", "")
            transcript.append({
                "role": "assistant",
                "content": content,
                "turn": turn_count,
            })

            # Deterministic escalation detection
            lower = content.lower()
            for signal in ESCALATION_SIGNALS:
                if signal in lower:
                    escalated = True
                    escalation_reason = signal
                    break

        # ── Tool calls logged for debugging / orient phase ─────────────
        elif etype == "agent.tool_use":
            transcript.append({
                "role": "tool_use",
                "tool": event.get("name"),
                "input": event.get("input"),
                "turn": turn_count,
            })

        # ── Session finished naturally ─────────────────────────────────
        elif etype == "session.idle":
            break

    return SessionMetrics(
        session_id=session_id,
        timestamp=datetime.utcnow().isoformat(),
        turn_count=turn_count,
        csat_score=None,
        nps_score=None,
        escalated=escalated,
        escalation_reason=escalation_reason,
        transcript=transcript,
    )
