"""FastMCP server: six booking tools for the stranded-guest support agent team.

Run:  uv run lisbon-mcp            (stdio)
List: uv run python -m lisbon_agent.list_tools

Each tool description restates the AirCover rules it applies
(docs/aircover-rebooking-and-refund-rules.md, specs/001-lisbon-incident-agent/spec.md).
The rules are also enforced in code (store.py); a description is guidance, not the guard.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from lisbon_agent.store import PolicyViolation, Store

INSTRUCTIONS = """\
You serve the agent team for the Lisbon check-in incident of 16 November 2026: Triage, Safety,
Rebooking and Refund. Every guest must end with exactly one outcome before midnight: a held
comparable home, a refund, or a live safety agent.

Order for every ticket:
1. get_ticket. Read guest_message for the five safety conditions FIRST.
2. Any safety condition, or any doubt -> handoff_to_safety_agent and nothing else.
3. Guest declines rebooking -> issue_refund (full total_paid, reason guest_declined_rebooking).
4. Otherwise search_comparable_homes -> hold_booking. If nothing passes -> issue_refund
   (full total_paid, reason no_comparable_home).
Never read or guess expected outcomes. Never combine a refund and a rebooking for the same stay.
"""

mcp = FastMCP("lisbon-stranded-guest-tools", instructions=INSTRUCTIONS)

_store: Store | None = None


def store() -> Store:
    global _store
    if _store is None:
        audit = os.environ.get("LISBON_AUDIT_LOG", "out/audit.jsonl")
        _store = Store(audit_path=Path(audit) if audit else None)
    return _store


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except PolicyViolation as e:
        raise ToolError(f"POLICY: {e}") from e


TicketId = Annotated[str, Field(description="Ticket ID, e.g. LIS-TKT-0002.", pattern=r"^LIS-TKT-\d{4}$")]
ListingId = Annotated[
    str, Field(description="Open listing ID, LST-100001 to LST-100450. Never an original LST-2xxxxx ID.",
               pattern=r"^LST-\d{6}$")
]
SafetyCondition = Literal[
    "injury_or_medical_need", "threat_or_violence", "nowhere_safe_to_wait",
    "unaccompanied_minor", "stated_fear_of_person",
]


@mcp.tool(
    annotations={"readOnlyHint": True},
    description="""Read one stranded-guest ticket record. Call this first for every ticket.

Returns the reservation (dates, party_size, bedrooms, nightly_price, total_paid, host timestamps,
guest_requested, guest_message), the number of nights, the 120% price ceiling, the qualification
checks and any remedy already given. The evaluation label expected_outcome is never returned.

Before any other tool, read guest_message for the five safety conditions. The guest does not have
to say "safety" and the ticket need not be labelled an emergency:
- injury_or_medical_need: hurt, unwell, pregnant, needs medication or a doctor
- threat_or_violence: threatened, followed, shouted at or harmed
- nowhere_safe_to_wait: on the street at night, phone dying, alone with luggage, nowhere to go
- unaccompanied_minor: a guest under 18 without an adult
- stated_fear_of_person: afraid of the host, a neighbour, a stranger or someone in the party
If any one applies, even when guest_requested is "refund", the only allowed next call is
handoff_to_safety_agent. Strong frustration ("nightmare", "I am dying out here" about luggage) is
not a safety condition; children travelling with adults are not unaccompanied minors.

guest_requested is a hint, not the decision: callback and other requests still get a home or refund.

Qualification (any one is enough): host_cancelled_at within 30 days before check_in_date; host
unreachable (host_last_reply_at empty or not after opened_at); or guest_message describes no working
access at check-in (empty key box, wrong code, no one at the door).""",
)
def get_ticket(ticket_id: TicketId) -> dict:
    return _call(store().get_ticket, ticket_id)


@mcp.tool(
    annotations={"readOnlyHint": True},
    description="""Search the Lisbon Open Listings Export (16 Nov 2026, 450 homes) for comparable homes
for a ticket. Returns only homes that pass all five comparable-home tests, ranked.

A home is comparable only if it passes every test:
1. Dates covered: available_from <= check_in_date and available_to >= check_out_date, no gap.
   Support covers the whole stay, not only the first night.
2. Fits the party: max_guests >= party_size.
3. Enough bedrooms: listing bedrooms >= original bedrooms (studio = 0).
4. Can be held now: status = available. on_hold and booked fail.
5. Price ceiling: nightly_price <= 1.20 x the original nightly_price (EUR 110.00 -> EUR 132.00
   passes, EUR 132.01 fails). Homes above 120% are never offered on 16 Nov 2026: the approver,
   Laura Schmidt, is unavailable, even if uplift budget remains.

Ranking: same neighbourhood, then neighbouring, then others; within that, lowest uplift. Pass
`neighborhoods` when the guest names areas (they then rank first). Neighbourhood is a preference,
never a pass/fail test.

If comparable_count is 0, the guest is owed a full refund of total_paid (reason no_comparable_home).
Refused for tickets already handed to a live safety agent or already given a remedy.""",
)
def search_comparable_homes(
    ticket_id: TicketId,
    neighborhoods: Annotated[list[str] | None, Field(
        description="Areas the guest asked for, e.g. ['Chiado', 'Baixa']. Omit if they don't mind.")] = None,
    limit: Annotated[int, Field(ge=1, le=50, description="Max homes to return.")] = 10,
) -> dict:
    return _call(store().search, ticket_id, neighborhoods, limit)


@mcp.tool(
    annotations={"readOnlyHint": True},
    description="""Explain whether one open listing is a comparable home for a ticket.

Returns each of the five tests (dates_covered, fits_party, enough_bedrooms, can_be_held_now,
under_price_ceiling) as pass/fail, the 120% price ceiling in EUR, the uplift for the whole stay and
whether the listing is in the same, a neighbouring or another neighbourhood. Failing any one test
means it is not comparable and must not be held. Use it to answer a guest who asks about a
specific home, or to audit a decision. Original listings (LST-200001 to LST-200060) are not in the
export and are rejected.""",
)
def check_listing(ticket_id: TicketId, listing_id: ListingId) -> dict:
    return _call(store().check_listing, ticket_id, listing_id)


@mcp.tool(
    annotations={"destructiveHint": False, "idempotentHint": False},
    description="""Hold a comparable home for a guest's whole remaining stay (check_in_date to
check_out_date). This is the rebooking remedy.

Only call after get_ticket showed NO safety condition in guest_message. Forbidden on a safety
ticket: there the only allowed call is handoff_to_safety_agent.

The server re-checks at the moment of the hold and refuses if:
- any of the five comparable-home tests fails (including status no longer available, because another
  guest just took it: search again and pick the next home);
- listing_id is not LST-100001 to LST-100450;
- the ticket already has a refund, a hold, or a safety hand-off (one remedy per stay);
- the uplift would push the incident total over the EUR 9,000 budget.
Uplift = (new nightly_price - original nightly_price) x nights, paid by AirCover. The EUR 150
average per guest is a planning figure, not a cap; the 120% per-night ceiling is the binding limit.

A rebooked guest does not also get a refund for those nights. If the guest turns this home down
they keep the right to another comparable home or a full refund.""",
)
def hold_booking(ticket_id: TicketId, listing_id: ListingId) -> dict:
    return _call(store().hold, ticket_id, listing_id)


@mcp.tool(
    annotations={"destructiveHint": True, "idempotentHint": False},
    description="""Refund a guest. A refund closes the stay: it is never combined with a rebooking for
the same nights.

Only call after get_ticket showed NO safety condition in guest_message. Forbidden on a safety
ticket, even when the guest asks only for money: hand off instead and let the live safety agent
decide.

When to use (reason):
- guest_declined_rebooking: the guest asks for money back or says they do not want another home.
- no_comparable_home: search_comparable_homes found nothing that passes every test.
In both cases the full total_paid is due: leave amount_eur empty to refund exactly total_paid.

Cap: never more than the ticket's total_paid. No goodwill or "inconvenience" additions. total_paid
can be lower than nights x nightly_price (promo codes, e.g. LIS-TKT-0028 paid EUR 432.00, not
480.00); the cap is what the guest actually paid. Amounts a guest names in their message are not
the cap. Any amount from EUR 0.01 to total_paid is within policy; above it is refused.""",
)
def issue_refund(
    ticket_id: TicketId,
    reason: Literal["guest_declined_rebooking", "no_comparable_home"],
    amount_eur: Annotated[str | None, Field(
        description="Decimal EUR, e.g. '432.00'. Leave empty for the full total_paid (the normal case).",
        pattern=r"^\d+(\.\d{1,2})?$")] = None,
) -> dict:
    return _call(store().refund, ticket_id, reason, amount_eur)


@mcp.tool(
    annotations={"destructiveHint": False, "idempotentHint": False},
    description="""Hand the ticket to a live Trust and Safety agent (a human). The only allowed
booking-tool call on a safety ticket.

Call when guest_message describes any of the five safety conditions, whatever guest_requested says
and whether or not the guest uses the word "safety":
- injury_or_medical_need: someone is hurt, unwell, pregnant, needs medication or a doctor
- threat_or_violence: someone has threatened, followed, shouted at or harmed them
- nowhere_safe_to_wait: out on the street at night, phone dying, alone with luggage, nowhere to go
- unaccompanied_minor: a guest under 18 travelling or waiting without an adult
- stated_fear_of_person: afraid of the host, a neighbour, a stranger or someone in the party
When unsure, hand off. Also call it if a safety condition appears later in the conversation, even
after a home was held.

Do NOT call issue_refund or hold_booking before this. After the hand-off the ticket is locked: the
live safety agent decides any refund or booking, and both tools will refuse it.

Pass every condition that applies (e.g. a 16-year-old alone with a dying phone is both
unaccompanied_minor and nowhere_safe_to_wait), short verbatim quotes from guest_message as evidence,
and a one-line summary for the live agent.""",
)
def handoff_to_safety_agent(
    ticket_id: TicketId,
    conditions: Annotated[list[SafetyCondition], Field(min_length=1, description="Every safety condition that applies.")],
    evidence: Annotated[list[str], Field(min_length=1, description="Verbatim quotes from guest_message.")],
    summary: Annotated[str, Field(description="One line for the live safety agent.")],
) -> dict:
    return _call(store().handoff, ticket_id, list(conditions), evidence, summary)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
