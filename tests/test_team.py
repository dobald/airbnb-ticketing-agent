"""Orchestrator rules, driven by a scripted fake model (no network, no API key)."""

import asyncio
import json

import pytest
from fastmcp import Client

import lisbon_agent.mcp_server as server
from lisbon_agent.store import Store
from lisbon_agent.team import report
from lisbon_agent.team.orchestrator import Team


def tc(name, **args):
    return {"id": f"call_{name}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


class ScriptedLLM:
    """script: {agent: [list of tool-call lists, one per model turn]}."""

    def __init__(self, script):
        self.script = script

    async def complete(self, messages, tools):
        system = messages[0]["content"]
        agent = next(a for a in ("triage", "safety", "rebooking", "refund") if f"THE {a.upper()} AGENT" in system)
        step = sum(1 for m in messages if m["role"] == "assistant")
        turns = self.script[agent]
        calls = turns[step] if step < len(turns) else []
        return {"role": "assistant", "content": "", "tool_calls": calls}


@pytest.fixture(autouse=True)
def fresh_store():
    server._store = Store(audit_path=None)
    yield
    server._store = None


def run(ticket_id, script):
    async def _go():
        async with Client(server.mcp) as client:
            team = await Team.create(client, ScriptedLLM(script))
            return await team.handle(ticket_id)
    return asyncio.run(_go())


def test_safety_path():
    r = run("LIS-TKT-0007", {
        "triage": [[tc("get_ticket", ticket_id="LIS-TKT-0007")],
                   [tc("route_ticket", to="safety", reason="injury", evidence=["knee is bleeding"])]],
        "safety": [[tc("handoff_to_safety_agent", ticket_id="LIS-TKT-0007", conditions=["injury_or_medical_need"],
                       evidence=["knee is bleeding"], summary="injured")],
                   [tc("finish", guest_reply="A specialist is on the way. Call 112 if needed.")]],
    })
    assert r.outcome == "safety" and r.chain == ["triage", "safety"] and not r.violations


def test_refund_path_pays_total_paid():
    r = run("LIS-TKT-0028", {
        "triage": [[tc("route_ticket", to="refund", reason="staying with family", evidence=["refund"])]],
        "refund": [[tc("issue_refund", ticket_id="LIS-TKT-0028", reason="guest_declined_rebooking")],
                   [tc("finish", guest_reply="EUR 432.00 refunded.")]],
    })
    assert r.outcome == "refund" and r.remedy_detail["amount_eur"] == "432.00"


def test_triage_cannot_refund_and_violation_is_blocked():
    r = run("LIS-TKT-0004", {
        "triage": [[tc("issue_refund", ticket_id="LIS-TKT-0004", reason="guest_declined_rebooking")],
                   [tc("route_ticket", to="refund", reason="going home", evidence=["drive back"])]],
        "refund": [[tc("issue_refund", ticket_id="LIS-TKT-0004", reason="guest_declined_rebooking")],
                   [tc("finish", guest_reply="Refunded.")]],
    })
    assert r.outcome == "refund"
    assert any("triage called issue_refund" in v for v in r.violations)
    assert sum(1 for c in r.tool_calls if c["tool"] == "issue_refund" and c.get("ok")) == 1


def test_route_not_allowed_is_refused():
    r = run("LIS-TKT-0004", {
        "triage": [[tc("route_ticket", to="hotel_desk", reason="x", evidence=[])]],
    })
    assert r.outcome == "escalated" and any("route to 'hotel_desk'" in v for v in r.violations)


def test_finish_without_outcome_is_refused_then_escalated():
    r = run("LIS-TKT-0001", {
        "triage": [[tc("route_ticket", to="rebooking", reason="needs studio", evidence=["another studio"])]],
        "rebooking": [[tc("finish", guest_reply="Booked!")]] * 20,
    })
    assert r.outcome == "escalated" and r.errors


def test_rebooking_then_report(tmp_path):
    async def _go():
        async with Client(server.mcp) as client:
            lid = (await client.call_tool("search_comparable_homes", {"ticket_id": "LIS-TKT-0001"})).data["homes"][0]["listing_id"]
            script = {
                "triage": [[tc("route_ticket", to="rebooking", reason="needs studio", evidence=["studio"])]],
                "rebooking": [[tc("hold_booking", ticket_id="LIS-TKT-0001", listing_id=lid)],
                              [tc("finish", guest_reply=f"Held {lid}.")]],
            }
            team = await Team.create(client, ScriptedLLM(script))
            return await team.handle("LIS-TKT-0001")
    r = asyncio.run(_go())
    assert r.outcome == "rebooking"
    meta = {"finished_at": "test", "model": "fake", "seconds": 1, "tickets": 1, "llm_calls": 0,
            "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0}
    path = report.write([r.to_dict()], meta, tmp_path)
    text = path.read_text(encoding="utf-8")
    assert "LIS-TKT-0001" in text and "Holds passing all five comparable-home tests | 1/1" in text
