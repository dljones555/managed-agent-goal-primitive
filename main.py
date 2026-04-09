"""
main.py — orchestrator.

Flow per customer session:
  1. Create a Managed Agent session
  2. Run the conversation (async SSE streaming)
  3. Merge in post-session survey scores
  4. Evaluate against deterministic gate
  5. Log to SQLite
  6. If enough failures → run OODA, hot-swap agent with revised KB

Run:
  pip install anthropic httpx
  export ANTHROPIC_API_KEY=sk-...
  python main.py
"""

import asyncio
import os

from metrics import MetricsGate, MetricsLogger
from ooda import run_ooda
from session import run_session
from setup import create_agent, create_environment, create_session

API_KEY = os.environ["ANTHROPIC_API_KEY"]
DB_PATH = "metrics.db"
KB_DIR = "kb"


async def handle_customer(
    message: str,
    csat_score: int,        # from post-session survey, 1–10
    nps_score: int,         # from post-session survey, 0–10
    agent_id: str,
    env_id: str,
    gate: MetricsGate,
    logger: MetricsLogger,
) -> dict:
    """
    Run one end-to-end customer service interaction.
    Returns the gate result dict, plus new_agent_id if OODA fired.
    """
    session_id = create_session(
        API_KEY, agent_id, env_id,
        title=f"CS: {message[:50]}",
    )

    # Run the conversation, stream events
    metrics = await run_session(session_id, API_KEY, message)

    # Inject survey scores (in production these arrive via webhook)
    metrics.csat_score = csat_score
    metrics.nps_score = nps_score

    # Deterministic gate — no LLM
    result = gate.evaluate(metrics)
    logger.log(metrics, result)

    status = "PASS ✓" if result["passed"] else f"FAIL ✗ {result['failures']}"
    print(f"  [{session_id[:10]}…] turns={metrics.turn_count} "
          f"CSAT={csat_score} NPS={nps_score} esc={metrics.escalated}  →  {status}")

    return result


async def main():
    gate = MetricsGate()
    logger = MetricsLogger(DB_PATH)

    # ── Bootstrap ────────────────────────────────────────────────────────────
    print("Setting up Managed Agent infrastructure…")
    agent_id = create_agent(API_KEY, KB_DIR)
    env_id = create_environment(API_KEY)

    # ── Simulate sessions (replace with real customer traffic) ───────────────
    # Tuple: (customer message, post-session CSAT 1–10, NPS 0–10)
    sessions = [
        ("My order hasn't arrived and it's been two weeks.", 3, 3),
        ("How do I return a damaged laptop?", 7, 8),
        ("I was charged twice for my subscription this month.", 2, 2),
        ("What's your return window for opened electronics?", 6, 7),
        ("I want to cancel my account immediately.", 4, 4),
        ("My refund hasn't shown up after 10 days.", 2, 3),
        ("Do you price match with Amazon?", 8, 9),
    ]

    current_agent_id = agent_id

    for message, csat, nps in sessions:
        result = await handle_customer(
            message, csat, nps,
            current_agent_id, env_id,
            gate, logger,
        )

        # ── OODA trigger (deterministic check on DB state) ────────────────
        if logger.should_run_ooda(min_failures=3):
            print("\n── OODA triggered ──────────────────────────────────────")
            revised = run_ooda(DB_PATH, API_KEY, KB_DIR)

            if revised:
                print(f"[OODA] KB files revised: {revised}")
                print("[OODA] Rebuilding agent with updated KB…")
                current_agent_id = create_agent(API_KEY, KB_DIR)
                print(f"[OODA] Hot-swapped to agent: {current_agent_id[:12]}…")
                print("────────────────────────────────────────────────────\n")

    # ── Dashboard ────────────────────────────────────────────────────────────
    print("\n── Dashboard ───────────────────────────────────────────────────")
    summary = logger.dashboard_summary()
    for k, v in summary.items():
        print(f"  {k:<22} {v}")


if __name__ == "__main__":
    asyncio.run(main())
