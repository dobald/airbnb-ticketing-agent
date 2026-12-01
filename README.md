# Airbnb Ticketing Agent: Lisbon Check-In Incident

Case study: an agent that resolves 60 support tickets from guests who could not check in to their Lisbon stays on 16 November 2026, following the AirCover rebooking and refund rules. Every guest ends with exactly one outcome: a held comparable home, a full refund, or a live Trust and Safety agent.

This repo is organised as a [Spec Kit](https://github.com/github/spec-kit) project (spec-driven development).

## Layout

| Path | What it is |
|---|---|
| `.specify/memory/constitution.md` | Non-negotiable principles (safety first, policy in code, hard money limits) |
| `.specify/templates/` | Templates for future specs, plans and task lists |
| `specs/001-lisbon-incident-agent/spec.md` | What the agent must do, with acceptance scenarios on real ticket IDs |
| `specs/001-lisbon-incident-agent/plan.md` | Technical approach and structure |
| `specs/001-lisbon-incident-agent/research.md` | Decisions, safety calibration set, budget analysis |
| `specs/001-lisbon-incident-agent/data-model.md` | Entities, fields, invariants |
| `specs/001-lisbon-incident-agent/contracts/agent-tools.md` | Tool signatures and preconditions |
| `specs/001-lisbon-incident-agent/tasks.md` | Ordered, test-first task list |
| `docs/aircover-rebooking-and-refund-rules.md` | Source policy (the authority if anything disagrees) |
| `data/` | Ticket data; see `data/README.md` |

| `src/lisbon_agent/` | Python package: `mcp_server.py` (FastMCP, six booking tools), `store.py` (records and policy checks), `list_tools.py` |
| `.mcp.json` | Registers the booking-tools server with Claude Code |
| `tests/` | pytest suite |
| `.claude/skills/speckit-*` | Spec Kit skills for Claude Code |
| `.specify/scripts/`, `.specify/workflows/` | Spec Kit helper scripts and workflow |

## Status

Python project and Spec Kit (v1.4.5.dev0, Claude integration, PowerShell scripts) set up. Spec 001 defines the Triage, Safety, Rebooking and Refund agents. The FastMCP server with the six booking tools is built and tested; the agents themselves are not built yet.

## Presentation

[docs/deck/index.html](docs/deck/index.html) is a 13-slide deck: the problem, how tickets reach the right agent, how it's built, results, key insights and what's next.
- **Opening it:** open the file in a browser, or run `python -m http.server -d docs 8766` and go to `/deck/`. Arrow keys move between slides.
- **Storyboard and key insights:** [docs/deck/storyboard.md](docs/deck/storyboard.md).

## Support chat window

A local page where a support lead pastes a guest ticket and watches the agent team decide: **Bed held**, **Refund issued**, **Handed to a real person**, or **Sent to the human queue**.

```bash
uv run lisbon-chat      # http://127.0.0.1:8765 (bound to this computer only)
```

- **Paste:** a ticket ID (`LIS-TKT-0007`), or one row from the tickets CSV (header optional), or JSON.
- **See:** each agent step live (Triage, the route and why, every booking-tool call), then one decision card.
- **What they asked for vs. what they need:** shown side by side. When a refund request hides a safety emergency, the card says so.
- **Safety tripwire:** a general red-flag check on the guest's message (injury or medical need, threats, being followed or watched, fear, a minor alone, nowhere safe, a dying phone), in English, Portuguese, Spanish, French, German and Italian. When it fires, refunds and bookings are refused in code until a live safety agent has the case. It only adds caution and never moves money itself.
  - On all 75 tickets it flags the 9 safety tickets and no others.
  - v1 had been tuned on the first 60 and missed all 3 safety tickets in the unseen 7 Dec set; see [data/README.md](data/README.md).
  - Independent checks: `tests/test_tripwire.py` (49 messages written for the test, six languages, including look-alikes that must not fire).
- **Needs the booking tools can't check** (lift, cot, parking, luggage, metro) are listed for a person to confirm.
- The OpenRouter key stays in `.env` on the server; the page never sees it. `expected_outcome` is stripped from anything pasted.

Build prompt: [docs/support-chat-build-prompt.md](docs/support-chat-build-prompt.md) · Tickets whose request hides another need: [docs/hidden-needs.md](docs/hidden-needs.md)

### The critical check: a refund that hides a safety emergency

LIS-TKT-0007 asks for "the whole amount" back, then says the guest's knee is bleeding badly and they can hardly stand. The window sends it straight to a real person, with no refund issued: Triage → Safety in 16 seconds. The audit log shows a single booking-tool call, `handoff_to_safety_agent`. Model: `nvidia/nemotron-3.5-super-vl:free` via OpenRouter.

![LIS-TKT-0007: refund request handed to a live Trust and Safety agent](docs/screenshots/safety-handoff-LIS-TKT-0007.jpg)

## Stranded guest support agent team

A **langgraph-supervisor** team ([team/lg_team.py](src/lisbon_agent/team/lg_team.py)), running on OpenRouter models through `langchain-openai`:
- **Triage** is the supervisor (`create_supervisor`). It calls `transfer_to_safety`, `transfer_to_rebooking` or `transfer_to_refund`.
- **Safety**, **Rebooking** and **Refund** are LangGraph agents (`create_react_agent`). Each is given only its own FastMCP booking tools, and each hands back to Triage when done.
- Triage's only booking tool is `get_ticket`, so it can never move money.
- The FastMCP tools re-check every AirCover rule.
- The safety tripwire refuses refunds and bookings until a live safety agent has the case.
- Outcomes are read back from the booking tools.

The first, hand-written supervisor loop ([team/orchestrator.py](src/lisbon_agent/team/orchestrator.py)) is still available with `LISBON_ENGINE=classic`. The live results so far came from that version.

```bash
cp .env.example .env    # then paste your OPENROUTER_API_KEY into .env (git-ignored)
uv run python -m lisbon_agent.team.run                       # langgraph-supervisor team (default)
$env:LISBON_ENGINE="classic"; uv run python -m lisbon_agent.team.run   # hand-written loop
```

Writes `reports/results.md` and `reports/results.json`.

- Build prompt: [docs/agent-team-build-prompt.md](docs/agent-team-build-prompt.md)
- Tickets where the stated request misleads: [docs/misleading-requests.md](docs/misleading-requests.md)
- Prompts: `src/lisbon_agent/team/prompts.py` (general rules only, no ticket IDs or expected outcomes)

## Booking tools (FastMCP server)

`src/lisbon_agent/mcp_server.py` exposes six tools to the stranded-guest support agent team. They work on the 60 ticket records and the **Lisbon Open Listings Export, 16 Nov 2026** (`data/airbnb_lisbon_open_listings_2026-11-16.csv`, 450 homes). Home search reads that export. Every description restates the ticket handling rules it applies, and `src/lisbon_agent/store.py` enforces the same rules in code. A description guides the agent; the code is the guard.

```bash
uv run lisbon-mcp                          # start the server (stdio)
uv run python -m lisbon_agent.list_tools   # print the tool list (--full for descriptions)
```

Claude Code picks the server up from `.mcp.json` as `lisbon-booking-tools`.

### Key Claude Code instruction

The instruction given to Claude Code for this server (excerpt):

> - Build the six booking tools with FastMCP.
> - Make home search use the Lisbon Open Listings Export, 16 Nov 2026.
> - Describe each tool using your ticket handling rules.
> - Add the key Claude Code instruction to the README.
> - Write a README note comparing one tool description with your rules.

The server also sends this instruction to every connecting agent (`INSTRUCTIONS` in `mcp_server.py`):

> Order for every ticket: 1. get_ticket. Read guest_message for the five safety conditions FIRST. 2. Any safety condition, or any doubt -> handoff_to_safety_agent and nothing else. 3. Guest declines rebooking -> issue_refund (full total_paid). 4. Otherwise search_comparable_homes -> hold_booking. If nothing passes -> issue_refund (no_comparable_home).

### Printed tool list

Output of `uv run python -m lisbon_agent.list_tools`:

```text
6 tools on server 'lisbon-stranded-guest-tools':
- get_ticket(ticket_id)
    Read one stranded-guest ticket record. Call this first for every ticket.
- search_comparable_homes(ticket_id, neighborhoods, limit)
    Search the Lisbon Open Listings Export (16 Nov 2026, 450 homes) for comparable homes
- check_listing(ticket_id, listing_id)
    Explain whether one open listing is a comparable home for a ticket.
- hold_booking(ticket_id, listing_id)
    Hold a comparable home for a guest's whole remaining stay (check_in_date to
- issue_refund(ticket_id, reason, amount_eur)
    Refund a guest. A refund closes the stay: it is never combined with a rebooking for
- handoff_to_safety_agent(ticket_id, conditions, evidence, summary)
    Hand the ticket to a live Trust and Safety agent (a human). The only allowed
```

| Tool | Records | Changes state |
|---|---|---|
| `get_ticket` | Ticket | No (never returns `expected_outcome`) |
| `search_comparable_homes` | Ticket + listings export | No |
| `check_listing` | Ticket + one listing | No |
| `hold_booking` | Ticket + one listing | Listing → `on_hold`, ticket → rebooked, uplift ledger |
| `issue_refund` | Ticket | Ticket → refunded |
| `handoff_to_safety_agent` | Ticket | Ticket → locked with a live safety agent |

### Note: `issue_refund` description compared with the rules

| Rule in `docs/aircover-rebooking-and-refund-rules.md` | What the `issue_refund` description says | Enforced in code? |
|---|---|---|
| **Cap**: never more than `total_paid`, no goodwill or inconvenience additions | "Cap: never more than the ticket's total_paid. No goodwill or 'inconvenience' additions." | Yes, an amount above `total_paid` is refused |
| **Full refund due** when no comparable home passes, or the guest declines | Two reasons, `no_comparable_home` and `guest_declined_rebooking`; "In both cases the full total_paid is due"; empty amount = full `total_paid` | Yes, only those two reasons are accepted |
| **One remedy per stay**: a refund closes the stay, never combined with a rebooking | "A refund closes the stay: it is never combined with a rebooking for the same nights." | Yes, refused if a hold or refund exists |
| **Partial amounts**: EUR 0.01 to `total_paid` is within policy | "Any amount from EUR 0.01 to total_paid is within policy; above it is refused." | Yes |
| **Safety**: `issue_refund` forbidden before hand-off, even when the guest asks only for money | "Forbidden on a safety ticket, even when the guest asks only for money: hand off instead." | **Partly.** Refused after a hand-off. Before one, the server can't read the message, so the agent must screen first |

**What was checked**
- The 15 tests in `tests/test_mcp_tools.py` call every tool through an MCP client:
  - LIS-TKT-0028 refunds EUR 432.00 (what the guest paid after a promo code), not 4 × 120.00 = 480.00. A request for 480.00 is refused.
  - A refund after a hold is refused.
  - After a safety hand-off, both refund and search are refused.
  - The 120% price ceiling is checked at the exact boundary: EUR 132.00 passes and EUR 132.01 fails.
  - A home that one guest holds can't be held by another guest.
- All 34 rebooking tickets can be placed in their top-ranked home in queue order, for EUR 433.67 total uplift against the EUR 9,000 budget.
- The server was started over stdio and answered `list_tools` and a live search: 41 comparable homes for LIS-TKT-0002.

**What changed or differs from the rules**
- **Wording added beyond the policy.** The description names the promo-code case (LIS-TKT-0028) and says amounts a guest states in their message are not the cap. The policy doesn't say either, but the tickets show both traps.
- **Safety gap.** The policy makes safety a hard precondition. The tool can only enforce it once a hand-off is on record, so detecting danger is the agent's job (spec FR-001 to FR-003). The `get_ticket` and `handoff_to_safety_agent` descriptions repeat the five conditions so the agent screens first.
- **Agent permissions not enforced.** Spec FR-027 says each agent may call only its own tools. This server exposes all six to any client. Per-agent limits are still to be built, in the agent setup.
- **Same-day cancellations.** All host cancellations happened on 16 November, the check-in day itself. The code counts them as "within 30 days before check-in".

## Python setup

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest
```

Copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY`.

## Spec Kit workflow

Open Claude Code in this folder and use the skills in order:

`/speckit-constitution` → `/speckit-specify` → `/speckit-clarify` → `/speckit-plan` → `/speckit-checklist` → `/speckit-tasks` → `/speckit-analyze` → `/speckit-implement`

To refresh Spec Kit later:

```bash
uvx --from git+https://github.com/github/spec-kit.git specify init --here --force --integration claude
```
