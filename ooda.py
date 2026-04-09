"""
ooda.py — the learning loop.

  Observe  → pull failing sessions from the metrics DB
  Orient   → Claude diagnoses root cause (doc/tool/policy/prompt gap)
  Decide   → map diagnoses to specific .md files
  Act      → write revised .md content and return list of changed files

The Orient step is the ONLY place an LLM is used in the feedback path.
Everything else is deterministic: DB queries, string writes, file I/O.
"""

import json
from datetime import date
from pathlib import Path

import anthropic

from metrics import MetricsLogger


# ── Orient system prompt ──────────────────────────────────────────────────────

ORIENT_SYSTEM = """
You are a quality analyst reviewing a customer service AI agent.

You will receive a JSON array of failing sessions — conversations where the
agent scored CSAT < 5, NPS < 5, used too many turns, or escalated unnecessarily.

Diagnose the ROOT CAUSE and output ONLY valid JSON, no markdown fences:

{
  "diagnoses": [
    {
      "failure_pattern": "<concise label for this cluster of failures>",
      "root_cause": "doc_gap | tool_gap | policy_gap | prompt_gap",
      "evidence": "<exact quotes or turn patterns that show the problem>",
      "affected_kb_file": "<e.g. returns-policy.md or escalation-thresholds.md>",
      "recommended_revision": "<the exact text to append to that file>"
    }
  ]
}

Root cause taxonomy:
  doc_gap     — KB didn't have the answer; agent hallucinated or admitted ignorance
  tool_gap    — agent needed data it couldn't fetch (bad tool output or missing tool)
  policy_gap  — escalation policy was ambiguous; agent escalated defensively
  prompt_gap  — system prompt instruction was unclear, missing, or contradictory
"""


# ── OODA phases ───────────────────────────────────────────────────────────────

def observe(logger: MetricsLogger, limit: int = 20) -> list[dict]:
    """Pull recent failing sessions. Pure DB read."""
    sessions = logger.get_failing_sessions(limit=limit)
    print(f"[OBSERVE] {len(sessions)} failing sessions collected.")
    return sessions


def orient(sessions: list[dict], client: anthropic.Anthropic) -> list[dict]:
    """
    LLM diagnosis over failing transcripts. Returns a list of diagnosis dicts.
    We cap transcript excerpts to keep context tight.
    """
    if not sessions:
        return []

    # Build lean summaries — last 6 turns + failure labels
    summaries = []
    for s in sessions[:12]:   # cap to avoid huge context
        summaries.append({
            "session_id": s["session_id"][-8:],     # short ID for readability
            "gate_failures": s["failures"],
            "csat": s["csat_score"],
            "nps": s["nps_score"],
            "turns": s["turn_count"],
            "escalated": s["escalated"],
            "last_6_turns": s["transcript"][-6:],
        })

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=2000,
        system=ORIENT_SYSTEM,
        messages=[{
            "role": "user",
            "content": json.dumps(summaries, indent=2),
        }],
    )

    raw = response.content[0].text.strip()
    diagnoses = json.loads(raw)["diagnoses"]

    print(f"[ORIENT] {len(diagnoses)} failure patterns identified:")
    for d in diagnoses:
        print(f"  → {d['failure_pattern']}  [{d['root_cause']}]  → {d['affected_kb_file']}")

    return diagnoses


def decide(diagnoses: list[dict]) -> list[dict]:
    """
    Filter and prioritise diagnoses before writing.
    Deterministic — no LLM. Just drops any diagnosis missing required fields.
    """
    valid = [
        d for d in diagnoses
        if d.get("affected_kb_file") and d.get("recommended_revision")
    ]
    print(f"[DECIDE] {len(valid)} actionable revisions selected.")
    return valid


def act(diagnoses: list[dict], kb_dir: str = "kb") -> list[str]:
    """
    Append recommended revisions to the target .md files.
    Writes are dated and annotated so diffs are auditable.
    """
    kb_path = Path(kb_dir)
    kb_path.mkdir(exist_ok=True)
    revised = []

    for d in diagnoses:
        target = kb_path / d["affected_kb_file"]
        existing = target.read_text() if target.exists() else ""

        block = (
            f"\n\n<!-- OODA revision {date.today()} "
            f"| pattern: {d['failure_pattern']} "
            f"| root_cause: {d['root_cause']} -->\n"
            f"{d['recommended_revision'].strip()}\n"
        )

        target.write_text(existing + block)
        revised.append(d["affected_kb_file"])
        print(f"[ACT] Revised {d['affected_kb_file']}")

    return revised


# ── Full loop ─────────────────────────────────────────────────────────────────

def run_ooda(db_path: str, api_key: str, kb_dir: str = "kb") -> list[str]:
    """
    Run one full OODA pass. Returns list of .md files that were revised.
    Called by main.py when MetricsLogger.should_run_ooda() is True.
    """
    client = anthropic.Anthropic(api_key=api_key)
    logger = MetricsLogger(db_path)

    sessions = observe(logger)
    if not sessions:
        return []

    diagnoses = orient(sessions, client)
    actionable = decide(diagnoses)
    revised = act(actionable, kb_dir)

    return revised
