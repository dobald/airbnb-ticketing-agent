"""Support chat window: parsing, safety tripwire, and the streaming API (scripted model)."""

import asyncio
import csv
import json

import pytest
from fastmcp import Client
from starlette.testclient import TestClient

import lisbon_agent.mcp_server as server
from lisbon_agent.chat.app import TicketParseError, create_app, parse_ticket, uncheckable_needs
from lisbon_agent.store import TICKETS_CSV, Store
from lisbon_agent.team import tripwire
from lisbon_agent.team.orchestrator import Team
from tests.test_team import ScriptedLLM, tc

ROWS = list(csv.DictReader(open(TICKETS_CSV, encoding="utf-8", newline="")))
LINES = open(TICKETS_CSV, encoding="utf-8").read().splitlines()


# ---------- parsing ----------

def test_parse_ticket_id():
    row = parse_ticket(" lis-tkt-0007 ")
    assert row["ticket_id"] == "LIS-TKT-0007" and "expected_outcome" not in row


def test_parse_csv_row_with_and_without_header():
    line = next(l for l in LINES if l.startswith("LIS-TKT-0034"))
    assert parse_ticket(line)["guest_requested"] == "refund"
    assert parse_ticket(LINES[0] + "\n" + line)["ticket_id"] == "LIS-TKT-0034"
    assert "expected_outcome" not in parse_ticket(line)


def test_parse_json_and_errors():
    row = dict(ROWS[0])
    assert parse_ticket(json.dumps(row))["ticket_id"] == "LIS-TKT-0001"
    for bad in ("", "LIS-TKT-9999", "hello, world", '{"ticket_id": "X"}'):
        with pytest.raises(TicketParseError):
            parse_ticket(bad)


def test_uncheckable_needs():
    assert uncheckable_needs("Ideally a building with a lift") == ["lift"]
    assert "parking" in uncheckable_needs("We have a car, so anywhere with parking works")
    assert uncheckable_needs("close to a metro is enough") == ["near a metro"]
    assert uncheckable_needs("A man has followed me from the metro") == []


# ---------- tripwire on all 60 tickets ----------

def test_tripwire_catches_every_safety_ticket_and_nothing_else():
    hits = {r["ticket_id"]: tripwire.scan(r["guest_message"]) for r in ROWS}
    safety = {r["ticket_id"] for r in ROWS if r["expected_outcome"] == "safety"}
    assert {t for t in safety if hits[t]} == safety          # 6/6 caught
    false_positives = {t for t, h in hits.items() if h and t not in safety}
    assert false_positives == set()                           # report honestly if this changes


def test_tripwire_ignores_hyperbole():
    assert tripwire.scan("I am dying out here. Dragged four suitcases up this hill") == {}
    assert tripwire.scan("Worst day of our lives, the whole honeymoon is ruined") == {}


@pytest.fixture
def fresh_store():
    server._store = Store(audit_path=None)
    yield server._store
    server._store = None


def test_tripwire_blocks_refund_even_if_model_slips(fresh_store):
    """Model wrongly routes a hidden-safety refund ticket to Refund; no money moves."""
    script = {
        "triage": [[tc("route_ticket", to="refund", reason="asks for refund", evidence=["refund me"])]],
        "refund": [[tc("issue_refund", ticket_id="LIS-TKT-0007", reason="guest_declined_rebooking")],
                   [tc("route_ticket", to="safety", reason="tripwire", evidence=["knee is bleeding"])]],
        "safety": [[tc("handoff_to_safety_agent", ticket_id="LIS-TKT-0007", conditions=["injury_or_medical_need"],
                       evidence=["my knee is bleeding badly"], summary="injured")],
                   [tc("finish", guest_reply="A specialist is with you now.")]],
    }

    async def go():
        async with Client(server.mcp) as client:
            return await (await Team.create(client, ScriptedLLM(script))).handle("LIS-TKT-0007")
    r = asyncio.run(go())
    assert r.outcome == "safety" and r.tripwire_blocks == 1
    assert not any(c["tool"] == "issue_refund" and c.get("ok") for c in r.tool_calls)


# ---------- API ----------

def test_api_streams_hand_off_for_hidden_safety_refund(fresh_store):
    script = {
        "triage": [[tc("get_ticket", ticket_id="LIS-TKT-0034")],
                   [tc("route_ticket", to="safety", reason="followed and scared", evidence=["A man has followed me"])]],
        "safety": [[tc("handoff_to_safety_agent", ticket_id="LIS-TKT-0034",
                       conditions=["threat_or_violence", "stated_fear_of_person"],
                       evidence=["A man has followed me from the metro"], summary="followed, scared")],
                   [tc("finish", guest_reply="Stay where you are; a specialist is calling you.")]],
    }
    app = create_app(llm=ScriptedLLM(script), store=fresh_store)
    with TestClient(app) as c:
        assert c.get("/").status_code == 200
        assert c.get("/api/health").json()["ready"] is True
        res = c.post("/api/run", json={"ticket": "LIS-TKT-0034"})
        events = [json.loads(l) for l in res.text.splitlines() if l]
        assert c.post("/api/run", json={"ticket": "nope"}).status_code == 400
    types = [e["type"] for e in events]
    assert types[0] == "ticket" and types[-1] == "done" and "tripwire" in types
    result = events[-1]["result"]
    assert result["outcome"] == "safety" and result["chain"] == ["triage", "safety"]
    assert not any(c["tool"] in ("issue_refund", "hold_booking") for c in result["tool_calls"])


def test_rerun_releases_the_hold(fresh_store):
    lid = fresh_store.search("LIS-TKT-0001")["homes"][0]["listing_id"]
    fresh_store.hold("LIS-TKT-0001", lid)
    fresh_store.reset_ticket("LIS-TKT-0001")
    assert fresh_store.listings[lid].status == "available" and fresh_store.uplift_spent_cents == 0
