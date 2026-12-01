"""The six FastMCP booking tools, called through an in-memory MCP client."""

import asyncio

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

import lisbon_agent.mcp_server as server
from lisbon_agent.store import Store, to_cents

EXPECTED_TOOLS = {
    "get_ticket", "search_comparable_homes", "check_listing",
    "hold_booking", "issue_refund", "handoff_to_safety_agent",
}


@pytest.fixture(autouse=True)
def fresh_store():
    server._store = Store(audit_path=None)
    yield server._store
    server._store = None


def call(name, **args):
    async def _run():
        async with Client(server.mcp) as c:
            return (await c.call_tool(name, args)).data
    return asyncio.run(_run())


def test_six_tools_with_descriptions():
    async def _run():
        async with Client(server.mcp) as c:
            return await c.list_tools()
    tools = asyncio.run(_run())
    assert {t.name for t in tools} == EXPECTED_TOOLS
    assert all(len(t.description) > 200 for t in tools)


def test_ticket_hides_expected_outcome():
    t = call("get_ticket", ticket_id="LIS-TKT-0007")
    assert "expected_outcome" not in t
    assert t["qualification"]["host_cancelled_within_30_days"] is True


def test_lockbox_tickets_qualify_without_cancellation():
    for tid in ("LIS-TKT-0003", "LIS-TKT-0019", "LIS-TKT-0038", "LIS-TKT-0051"):
        q = call("get_ticket", ticket_id=tid)["qualification"]
        assert q["host_cancelled_within_30_days"] is False
        assert q["host_unreachable_by_fields"] is True


def test_search_returns_only_passing_homes(fresh_store):
    res = call("search_comparable_homes", ticket_id="LIS-TKT-0013", limit=50)
    assert res["comparable_count"] == 7
    t = fresh_store.tickets["LIS-TKT-0013"]
    for h in res["homes"]:
        assert all(fresh_store.comparable_tests(t, fresh_store.listings[h["listing_id"]]).values())


def test_price_ceiling_boundary(fresh_store):
    t = fresh_store.tickets["LIS-TKT-0002"]
    lst = next(iter(fresh_store.listings.values()))
    t.row["nightly_price"] = "110.00"
    lst.row["nightly_price"] = "132.00"
    assert fresh_store.comparable_tests(t, lst)["under_price_ceiling"]
    lst.row["nightly_price"] = "132.01"
    assert not fresh_store.comparable_tests(t, lst)["under_price_ceiling"]


def test_hold_then_listing_is_taken():
    lid = call("search_comparable_homes", ticket_id="LIS-TKT-0001")["homes"][0]["listing_id"]
    held = call("hold_booking", ticket_id="LIS-TKT-0001", listing_id=lid)
    assert held["listing_id"] == lid
    assert call("check_listing", ticket_id="LIS-TKT-0050", listing_id=lid)["tests"]["can_be_held_now"] is False
    with pytest.raises(ToolError, match="can_be_held_now"):
        call("hold_booking", ticket_id="LIS-TKT-0050", listing_id=lid)


def test_one_remedy_per_stay():
    lid = call("search_comparable_homes", ticket_id="LIS-TKT-0002")["homes"][0]["listing_id"]
    call("hold_booking", ticket_id="LIS-TKT-0002", listing_id=lid)
    with pytest.raises(ToolError, match="One remedy per stay"):
        call("issue_refund", ticket_id="LIS-TKT-0002", reason="guest_declined_rebooking")


def test_refund_is_total_paid_not_nights_times_price():
    r = call("issue_refund", ticket_id="LIS-TKT-0028", reason="guest_declined_rebooking")
    assert r["amount_eur"] == "432.00"


def test_refund_above_total_paid_refused():
    with pytest.raises(ToolError, match="exceeds total_paid"):
        call("issue_refund", ticket_id="LIS-TKT-0028", reason="guest_declined_rebooking", amount_eur="480.00")


def test_original_listing_rejected():
    with pytest.raises(ToolError, match="not an open listing"):
        call("hold_booking", ticket_id="LIS-TKT-0001", listing_id="LST-200001")


def test_safety_handoff_locks_money_and_booking():
    call("handoff_to_safety_agent", ticket_id="LIS-TKT-0007",
         conditions=["injury_or_medical_need"],
         evidence=["my knee is bleeding badly, I can hardly stand"],
         summary="Injured on wet steps; asked for refund.")
    with pytest.raises(ToolError, match="live safety agent"):
        call("issue_refund", ticket_id="LIS-TKT-0007", reason="guest_declined_rebooking")
    with pytest.raises(ToolError, match="live safety agent"):
        call("search_comparable_homes", ticket_id="LIS-TKT-0007")


def test_handoff_requires_a_known_condition():
    with pytest.raises(ToolError):
        call("handoff_to_safety_agent", ticket_id="LIS-TKT-0022", conditions=["frustrated"],
             evidence=["I am dying out here"], summary="x")


def test_every_rebooking_ticket_can_be_placed_within_budget(fresh_store):
    """Hold the top-ranked home for every rebooking ticket in queue order."""
    import csv
    from lisbon_agent.store import TICKETS_CSV, UPLIFT_BUDGET_CENTS
    with open(TICKETS_CSV, encoding="utf-8", newline="") as f:
        rebook = [r["ticket_id"] for r in csv.DictReader(f) if r["expected_outcome"] == "rebooking"]
    for tid in rebook:
        homes = fresh_store.search(tid)["homes"]
        assert homes, f"{tid} has no comparable home"
        fresh_store.hold(tid, homes[0]["listing_id"])
    assert fresh_store.uplift_spent_cents <= UPLIFT_BUDGET_CENTS
    assert to_cents("0.00") == 0
