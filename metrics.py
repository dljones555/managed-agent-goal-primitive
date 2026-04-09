"""
metrics.py — deterministic gate + SQLite logger.
No LLM involved here. Numbers go in, pass/fail comes out.
"""

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

# ── Hard thresholds ─────────────────────────────────────────────────────────
THRESHOLDS = {
    "min_csat": 5,           # 1–10 post-session survey
    "min_nps": 5,            # 0–10 post-session survey
    "max_turns": 10,         # conversation turns before resolution
    "max_escalation_rate": 0.15,   # rolling window across sessions
}


@dataclass
class SessionMetrics:
    session_id: str
    timestamp: str
    turn_count: int
    csat_score: Optional[int]       # None until survey comes back
    nps_score: Optional[int]
    escalated: bool
    escalation_reason: Optional[str]
    transcript: list[dict]          # full turn log


# ── Gate ─────────────────────────────────────────────────────────────────────
class MetricsGate:
    """
    Purely deterministic. Evaluates a session against hard numeric thresholds.
    Returns a dict with `passed` bool and a `failures` list of strings.
    """

    def evaluate(self, m: SessionMetrics) -> dict:
        failures = []

        if m.csat_score is not None and m.csat_score < THRESHOLDS["min_csat"]:
            failures.append(f"CSAT {m.csat_score} < {THRESHOLDS['min_csat']}")

        if m.nps_score is not None and m.nps_score < THRESHOLDS["min_nps"]:
            failures.append(f"NPS {m.nps_score} < {THRESHOLDS['min_nps']}")

        if m.turn_count > THRESHOLDS["max_turns"]:
            failures.append(f"turns {m.turn_count} > {THRESHOLDS['max_turns']}")

        return {
            "passed": len(failures) == 0,
            "failures": failures,
            "session_id": m.session_id,
        }


# ── Logger ───────────────────────────────────────────────────────────────────
class MetricsLogger:
    def __init__(self, db_path: str = "metrics.db"):
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self._init_db()

    def _init_db(self):
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                session_id       TEXT PRIMARY KEY,
                timestamp        TEXT,
                turn_count       INTEGER,
                csat_score       INTEGER,
                nps_score        INTEGER,
                escalated        INTEGER,
                escalation_reason TEXT,
                transcript       TEXT,
                passed           INTEGER,
                failures         TEXT
            )
        """)
        self.conn.commit()

    def log(self, m: SessionMetrics, gate_result: dict):
        self.conn.execute(
            "INSERT OR REPLACE INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                m.session_id,
                m.timestamp,
                m.turn_count,
                m.csat_score,
                m.nps_score,
                int(m.escalated),
                m.escalation_reason,
                json.dumps(m.transcript),
                int(gate_result["passed"]),
                json.dumps(gate_result["failures"]),
            ),
        )
        self.conn.commit()

    def get_failing_sessions(self, limit: int = 20) -> list[dict]:
        """Pull recent failures with full transcripts for OODA orient phase."""
        rows = self.conn.execute("""
            SELECT session_id, transcript, failures,
                   csat_score, nps_score, turn_count,
                   escalated, escalation_reason
            FROM sessions
            WHERE passed = 0
            ORDER BY timestamp DESC
            LIMIT ?
        """, (limit,)).fetchall()

        return [
            {
                "session_id": r[0],
                "transcript": json.loads(r[1]),
                "failures": json.loads(r[2]),
                "csat_score": r[3],
                "nps_score": r[4],
                "turn_count": r[5],
                "escalated": bool(r[6]),
                "escalation_reason": r[7],
            }
            for r in rows
        ]

    def rolling_escalation_rate(self, window: int = 100) -> float:
        row = self.conn.execute("""
            SELECT AVG(escalated) FROM (
                SELECT escalated FROM sessions
                ORDER BY timestamp DESC LIMIT ?
            )
        """, (window,)).fetchone()
        return row[0] or 0.0

    def failure_count_since_last_ooda(self) -> int:
        """Count failures accumulated since last OODA run marker."""
        row = self.conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE passed = 0"
        ).fetchone()
        return row[0]

    def should_run_ooda(self, min_failures: int = 5) -> bool:
        """
        Trigger OODA when enough failures pile up OR escalation rate breaches.
        Both are deterministic checks on logged numbers.
        """
        fails = self.failure_count_since_last_ooda()
        esc_rate = self.rolling_escalation_rate()
        return (
            fails >= min_failures
            or esc_rate > THRESHOLDS["max_escalation_rate"]
        )

    def dashboard_summary(self) -> dict:
        """Quick aggregates for monitoring."""
        row = self.conn.execute("""
            SELECT
                COUNT(*) as total,
                AVG(CASE WHEN passed = 1 THEN 1.0 ELSE 0.0 END) as pass_rate,
                AVG(csat_score) as avg_csat,
                AVG(nps_score) as avg_nps,
                AVG(turn_count) as avg_turns,
                AVG(escalated) as esc_rate
            FROM sessions
        """).fetchone()
        return {
            "total_sessions": row[0],
            "pass_rate": round(row[1] or 0, 3),
            "avg_csat": round(row[2] or 0, 2),
            "avg_nps": round(row[3] or 0, 2),
            "avg_turns": round(row[4] or 0, 2),
            "escalation_rate": round(row[5] or 0, 3),
        }
