4/8/2026

Anthropic dropped Claude Managed Agents beta preview. 

My amateur AI research has looked towards Goal as a primitive that is determnistic and uses metrics in an OODA loop. I looked briefly at the Outcomes API and had Claude generate some code for this pattern. The CMA is outcomes that are rubric based and judged by the LLM. 

To me, a agentic or AI loop goal is more like:

*Handle customer service with a CAPS or NPS of x in less than 10 turns and less than 15% escalation rate. Log metrics for these and OODA (observe, orient, detect, act). Evaluate this in a **deterministic** manner not in the LLM. Learn from these and customer interactions sessions and adjust context accordinlgy (instructions, docs and tools use), and record the learning in .md files.

https://platform.claude.com/docs/en/managed-agents/overview

You're describing something architecturally cleaner than what the Outcomes API does today — **hard metric thresholds as exit criteria, not rubric-graded prose**. Let me map out what this would look like as a real system.Exactly right — these are **hard numeric gates**, not LLM grading. Here's the architecture I'd build around that model:The key distinction in what you're describing vs the Outcomes API is **who grades** and **what triggers the loop**.

**Metrics gate — purely deterministic.** No LLM involved. After each session, you compute three numbers from logs: CSAT/NPS from the post-chat survey response, turn count from the event stream, escalation from a boolean flag. These are compared to hard thresholds. A session either passes or it doesn't. No judgment call.

**OODA loop — triggered by threshold breach, not by LLM opinion.** When a session fails any of the three gates, the Orient phase is where the intelligence lives. The agent looks at the transcript and asks: was the failure because the knowledge base had a wrong or missing answer (doc gap)? Because a tool returned bad data? Because the escalation policy was ambiguous and the agent escalated defensively? That diagnosis can itself use an LLM — but it's grading *context quality*, not grading the conversation.

**Act phase writes structured .md files.** Something like `kb/returns-policy.md` getting a new section, or `tools/order-lookup.md` getting a corrected schema, or `policy/escalation-thresholds.md` getting a clearer decision tree. These are versioned, diffable, human-reviewable artifacts. The next session pulls from the revised context.

The metric logging sits outside all of this — per-session rows that aggregate into dashboards: rolling CSAT mean, p95 turn count, weekly escalation rate. The OODA loop fires when the rolling average breaches, not just individual sessions.

This is a much tighter system than rubric grading because the exit criteria are observable and the learning loop targets the *cause* of failure, not just the outcome.