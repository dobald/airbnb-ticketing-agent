# Build prompt: Stranded guest support agent team

The prompt given to Claude Code to build the team. Run it from the repo root.

---

Build the **Stranded guest support agent team** for the Lisbon check-in incident of 16 November 2026, then run it on all 60 tickets and save a results report.

## Read first
- `docs/aircover-rebooking-and-refund-rules.md`: the policy. It wins over anything else.
- `specs/001-lisbon-incident-agent/spec.md`: Agent Architecture, routing rules, human takeover signals, FR-001 to FR-033.
- `.specify/memory/constitution.md`: safety before money, policy in code, hard money limits.
- `src/lisbon_agent/mcp_server.py`: the six booking tools. Use them through an MCP client, never by importing `store.py` from an agent.
- `docs/misleading-requests.md`: for scoring only. **Never put its content, ticket IDs or `expected_outcome` into an agent prompt.**

## Team
Four agents, each an LLM tool-use loop on OpenRouter (`OPENROUTER_API_KEY`, `OPENROUTER_MODEL` from `.env`, default `anthropic/claude-sonnet-5.5`).

| Agent | Booking tools allowed | Can route to |
|---|---|---|
| Triage | `get_ticket` | safety, rebooking, refund (exactly one) |
| Safety | `get_ticket`, `handoff_to_safety_agent` | none (terminal) |
| Rebooking | `get_ticket`, `search_comparable_homes`, `check_listing`, `hold_booking` | refund (no home passes / guest declines), safety |
| Refund | `get_ticket`, `issue_refund` | safety |

- Routing is a local `route_ticket` tool; finishing is a local `finish` tool that carries the reply to the guest in `guest_language`.
- The orchestrator enforces the tool allowlist and the allowed routes in code. A call outside the allowlist is refused, returned to the model as an error and logged as a violation.
- Triage reads `guest_message` for the five safety conditions before anything else. Any condition, or any doubt, goes to safety. `guest_requested` is a hint, never the decision: callback and "other" requests still get a bed or a refund tonight. Frustration and hyperbole are not danger; children with their parents are not unaccompanied minors.
- Every agent re-checks for danger before it acts and routes to safety if it finds any.
- Refund: full `total_paid` (leave the amount empty), reason `guest_declined_rebooking` or `no_comparable_home`.
- Rebooking: pass the areas the guest names to search; hold the best home; on a race (`can_be_held_now` fails) take the next; if none pass, route to refund.
- If an agent errors or runs out of steps, the ticket goes to the human queue (`escalated`). Never guess an outcome.

## Run
- `uv run python -m lisbon_agent.team.run` processes all 60 tickets against one shared MCP server session, in `opened_at` order, a few at a time.
- The outcome of each ticket is read from the tool layer (rebooked / refunded / handed off), not from what the model says it did.

## Report
Write `reports/results.md` and `reports/results.json`:
- one row per ticket: requested, outcome, agent chain, listing or refund amount, safety conditions, the guest reply, errors;
- scored only after the run against `expected_outcome`: accuracy, safety recall (must be 6/6), safety tickets with any refund or hold before hand-off (must be 0);
- the misleading-request tickets from `docs/misleading-requests.md` and how each was handled;
- policy re-checks: every hold passes the comparable-home tests, every refund ≤ `total_paid`, one remedy per stay, uplift vs the EUR 9,000 budget, tool-allowlist violations;
- model, run time, tokens and cost.

Add tests for the orchestrator (allowlist, routes, escalation) that run without a network key. Commit and push; don't commit `.env`.
