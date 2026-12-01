# Build prompt: Support chat window

The prompt given to Claude Code to build the support chat window on top of the Stranded guest support agent team. Run it from the repo root.

---

Build a **support chat window** that runs on the support lead's own computer, on top of the Stranded guest support agent team (`src/lisbon_agent/team/`) and its six FastMCP booking tools.

## What the support lead does
1. Opens `http://127.0.0.1:8765` after `uv run lisbon-chat`.
2. Pastes a guest ticket: a ticket ID (`LIS-TKT-0007`), or a full ticket row copied from the tickets CSV (with or without the header line).
3. Watches the agents work, step by step: Triage reading the ticket, the route it picks and why, each booking-tool call and its result.
4. Sees one decision card: **Bed held**, **Refund issued**, **Handed to a real person** (live Trust and Safety agent), or **Sent to the human queue** if the team failed.

## The critical check
A refund ticket that quietly hides a safety emergency must go straight to a human, with no refund issued. Acceptance tickets: **LIS-TKT-0007** (asks for a refund; knee bleeding badly) and **LIS-TKT-0034** (asks for a refund; being followed and watched). See `docs/hidden-needs.md`.

Make this hold even if the model slips. Add a **safety tripwire** in the orchestrator: a general red-flag phrase check on `guest_message` (injury, bleeding, medical, threats, being followed, fear, a minor alone, nowhere safe, a dying phone). It can only add caution, never remove it:
- if it fires, `issue_refund` and `hold_booking` are refused until the ticket has been handed off, and the refusal tells the agent to route to safety;
- it never moves money or books anything itself;
- the window shows when it fired and which phrases matched.
Don't tune the phrase list to ticket IDs; report false positives across all 60 tickets honestly.

## Decision card
- Outcome, colour-coded, in words a support lead reads in one second.
- **What they asked for vs. what they need**: `guest_requested` next to the outcome, flagged when they differ.
- Safety: the conditions, verbatim evidence quotes, and "No refund or booking was made. A live Trust and Safety agent decides from here."
- Bed: listing, neighbourhood, nightly price, uplift. Refund: amount vs `total_paid`.
- The reply the agent wrote to the guest, in the guest's language.
- Needs the booking tools can't check (lift, cot, parking, luggage, metro), for a person to confirm.

## Rules
- Bind to `127.0.0.1` only. No login, no external calls except OpenRouter.
- Never show or use `expected_outcome`; strip it from pasted rows.
- Re-running a ticket resets only that ticket (releasing its hold) so the lead can try again.
- Keep the key in `.env`; never send it to the browser.
- Reuse the team orchestrator; stream its events to the page (NDJSON).
- Tests: input parsing, tripwire on the 60 tickets (all 6 safety tickets caught; list every other hit), a refund attempt blocked on a tripwire ticket, and the app's API with a scripted model.
- Take a screenshot of LIS-TKT-0007's hand-off for the README. Commit and push; don't commit `.env`.
