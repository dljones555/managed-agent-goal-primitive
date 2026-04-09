# Managed Agent Goal Primitive

A deterministic, metrics-driven learning system for AI customer service agents using Claude Managed Agents API and OODA (Observe–Orient–Decide–Act) feedback loops.

## The Problem

Traditional AI agent evaluation relies on LLM-based rubric grading—subjective judgments about whether conversations were "good." This project implements a fundamentally different approach: **hard metric thresholds as exit criteria**, combined with **deterministic root cause analysis**.

## The Approach

This system defines customer service success with three observable metrics:

- **CSAT/NPS**: Post-session survey scores (deterministic gates: CSAT ≥ 5, NPS ≥ 5)
- **Turn Count**: Conversation efficiency (hard cap: 10 turns max)
- **Escalation Rate**: Policy adherence (target < 15%)

When sessions fail these gates, an OODA loop diagnoses *why* and learns:

1. **Observe**: Query failing sessions from metrics DB
2. **Orient**: LLM diagnoses root cause (doc gap? tool gap? policy gap? prompt gap?)
3. **Decide**: Map diagnosis to specific knowledge base files
4. **Act**: Write revised `.md` files to fix the gap, hot-swap agent

The next agent session pulls revised context. Learning is **versioned, diffable, human-reviewable**.

## Architecture

```
main.py
  ├─ session.py       Run a customer conversation (async SSE streaming)
  ├─ metrics.py       Deterministic gate evaluation + SQLite logging
  └─ ooda.py          Diagnosis and learning loop
  
setup.py             Create/refresh Managed Agents and sandboxed environments
kb/                  Knowledge base (returns-policy.md, escalation-thresholds.md, etc.)
metrics.db           Session metrics and transcripts (auto-created)
```

## Installation

### Using uv (recommended)

```bash
uv sync
```

### Using pip

```bash
pip install anthropic httpx
```

## Setup

1. **Export your API key**:
   ```bash
   export ANTHROPIC_API_KEY=sk-...
   ```

2. **Create a `kb/` directory with knowledge base files**:
   ```bash
   mkdir kb
   cp billing-faq.md escalation-thresholds.md returns-policy.md kb/
   ```

3. **Run the system**:
   ```bash
   uv run python main.py
   ```

## How It Works

### Session Flow

1. Customer sends message → create Managed Agent session
2. Agent responds (SSE event stream) → turn count, escalation signals captured
3. Post-session survey scores arrive (CSAT 1–10, NPS 0–10)
4. **Deterministic gate** evaluates against hard thresholds
5. Metrics logged to SQLite
6. If rolling failures exceed threshold → **OODA triggered**

### OODA Phases

**Observe**: `MetricsLogger.get_failing_sessions()` pulls recent failures from the DB.

**Orient**: Claude analyzes transcripts and diagnoses root cause:
- `doc_gap`: KB doesn't contain the answer
- `tool_gap`: Agent needed data it couldn't fetch
- `policy_gap`: Escalation policy was ambiguous
- `prompt_gap`: System instructions unclear/contradictory

**Decide**: Map each diagnosis to a target `.md` file.

**Act**: Append revised content to the KB file. (Next `create_agent()` call picks up the changes.)

## Key Files

### `metrics.py`
- `SessionMetrics`: Dataclass capturing turn count, survey scores, escalation flag, transcript
- `MetricsGate`: Evaluates sessions against hard thresholds (no LLM)
- `MetricsLogger`: SQLite logger for sessions and rolling aggregate queries

### `session.py`
- `run_session()`: Async manager for a single customer conversation
- Parses SSE events from Managed Agents API
- Detects escalation via string matching (`ESCALATION_SIGNALS`)

### `ooda.py`
- `observe()`: Query failing sessions
- `orient()`: Claude diagnoses root cause (only LLM step in feedback)
- `decide()`: Maps diagnosis to KB file
- `act()`: Writes revised content

### `setup.py`
- `load_kb()`: Concatenates all `kb/*.md` files into system prompt
- `create_agent()`: Registers a new agent with current KB context
- `create_environment()`: Spins up a sandboxed execution environment

## Configuration

### Hard Thresholds (metrics.py)

```python
THRESHOLDS = {
    "min_csat": 5,               # 1–10
    "min_nps": 5,                # 0–10
    "max_turns": 10,             # per session
    "max_escalation_rate": 0.15, # rolling window
}
```

Customize these in `metrics.py` to fit your SLAs.

### System Prompt (setup.py)

Edit `SYSTEM_TEMPLATE` to change agent instructions. The KB content is auto-injected; you only manage the prompt boilerplate.

## Example Workflow

```python
# main.py simulates 7 customer issues
# If 3+ fail → OODA runs:
for message, csat, nps in sessions:
    result = await handle_customer(message, csat, nps, agent_id, env_id, gate, logger)
    
    if logger.should_run_ooda(min_failures=3):
        revised = run_ooda(DB_PATH, API_KEY, KB_DIR)
        # KB files are now updated; next agent pulls revised content
        current_agent_id = create_agent(API_KEY, KB_DIR)
```

## Database Schema

The SQLite schema captures everything needed for root cause analysis:

```sql
CREATE TABLE sessions (
    session_id TEXT PRIMARY KEY,
    timestamp TEXT,
    turn_count INTEGER,
    csat_score INTEGER,
    nps_score INTEGER,
    escalated INTEGER,
    escalation_reason TEXT,
    transcript TEXT,        -- JSON array of turns
    passed INTEGER,         -- gate result
    failures TEXT           -- JSON array of failure strings
);
```

## Why This Matters

**Rubric grading** asks "Was this conversation good?" and relies on LLM judgment.

**Metrics gates** asks "Did we hit our SLAs?" and rely on observable numbers. If we miss an SLA, we diagnose the gap systematically, versioning every fix.

This is operationally tighter because:
- Exit criteria are **not negotiable** (5 < nps < 5 doesn't exist)
- Learning targets **root causes**, not symptoms
- Every fix is **auditable** (git diff on `.md` files shows what changed and why)

## Development

### Run Tests

```bash
uv run pytest
```

### Code Style

```bash
uv run black .
uv run ruff check .
```

## License

MIT

## Notes

- **Managed Agents API** moves fast; this uses the April 2026 beta (`managed-agents-2026-04-01`)
- **Environment reuse**: One environment can span many sessions; agents are remapped per OODA cycle
- **Escalation detection**: Pure string matching (`ESCALATION_SIGNALS`), no NLP—simple and auditable
- **LLM usage**: Only in Orient phase; all other steps are deterministic code
