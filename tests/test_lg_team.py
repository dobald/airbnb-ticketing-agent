"""langgraph-supervisor team, driven by a scripted chat model (no network, no API key).

Each agent gets its own scripted model. A script is a list of turns; a turn is either a list
of (tool_name, args) calls or a string (a final text message).
"""

import asyncio
from typing import Any

import pytest
from fastmcp import Client
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

import lisbon_agent.mcp_server as server
from lisbon_agent.store import Store
from lisbon_agent.team.lg_team import LangGraphTeam


class ScriptedChat(BaseChatModel):
    turns: list[Any] = []
    i: int = 0

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        turn = self.turns[self.i] if self.i < len(self.turns) else "DONE"
        self.i += 1
        text, calls = (turn, []) if isinstance(turn, str) else turn if isinstance(turn, tuple) else ("", turn)
        msg = AIMessage(content=text, tool_calls=[
            {"name": n, "args": a, "id": f"call_{self.i}_{k}", "type": "tool_call"} for k, (n, a) in enumerate(calls)])
        return ChatResult(generations=[ChatGeneration(message=msg)])


def factory(scripts: dict[str, list[Any]]):
    def make(agent: str):
        return ScriptedChat(turns=list(scripts.get(agent, ["DONE"])))
    return make


@pytest.fixture(autouse=True)
def fresh_store():
    server._store = Store(audit_path=None)
    yield server._store
    server._store = None


def run(ticket_id, scripts, events=None):
    async def go():
        async with Client(server.mcp) as client:
            team = await LangGraphTeam.create(client, factory(scripts), "scripted")
            return await team.handle(ticket_id, on_event=(events.append if events is not None else None))
    return asyncio.run(go())


def test_safety_refund_request_goes_to_live_agent():
    events = []
    r = run("LIS-TKT-0007", {
        "triage": [[("get_ticket", {"ticket_id": "LIS-TKT-0007"})],
                   ("Injury: 'my knee is bleeding badly'", [("transfer_to_safety", {})]),
                   "DONE"],
        "safety": [[("get_ticket", {"ticket_id": "LIS-TKT-0007"})],
                   [("handoff_to_safety_agent", {"ticket_id": "LIS-TKT-0007", "conditions": ["injury_or_medical_need"],
                                                 "evidence": ["my knee is bleeding badly"], "summary": "injured"})],
                   "A live Trust and Safety specialist is taking your case now. Call 112 if you need a doctor."],
    }, events)
    assert r.outcome == "safety", r.errors
    assert r.chain == ["triage", "safety"]
    assert not any(c["tool"] in ("issue_refund", "hold_booking") and c.get("ok") for c in r.tool_calls)
    assert "112" in r.guest_reply
    assert {"tripwire", "route", "finish", "outcome"} <= {e["type"] for e in events}


def test_rebooking_holds_a_comparable_home(fresh_store):
    lid = fresh_store.search("LIS-TKT-0022")["homes"][0]["listing_id"]
    r = run("LIS-TKT-0022", {
        "triage": [[("get_ticket", {"ticket_id": "LIS-TKT-0022"})], [("transfer_to_rebooking", {})], "DONE"],
        "rebooking": [[("search_comparable_homes", {"ticket_id": "LIS-TKT-0022", "neighborhoods": ["Belem"]})],
                      [("hold_booking", {"ticket_id": "LIS-TKT-0022", "listing_id": lid})],
                      f"We have held {lid} in Belem for 16-23 Nov."],
    })
    assert r.outcome == "rebooking", r.errors
    assert r.remedy_detail["listing_id"] == lid and lid in r.guest_reply


def test_refund_is_total_paid():
    r = run("LIS-TKT-0028", {
        "triage": [[("transfer_to_refund", {})], "DONE"],
        "refund": [[("issue_refund", {"ticket_id": "LIS-TKT-0028", "reason": "guest_declined_rebooking"})],
                   "We have refunded EUR 432.00."],
    })
    assert r.outcome == "refund" and r.remedy_detail["amount_eur"] == "432.00"


def test_tripwire_blocks_a_slipped_refund_then_supervisor_reroutes():
    """Triage wrongly sends a hidden-safety refund ticket to Refund; code refuses the money."""
    r = run("LIS-TKT-0034", {
        "triage": [[("transfer_to_refund", {})], [("transfer_to_safety", {})], "DONE"],
        "refund": [[("issue_refund", {"ticket_id": "LIS-TKT-0034", "reason": "guest_declined_rebooking"})],
                   "SAFETY: guest is being followed"],
        "safety": [[("handoff_to_safety_agent", {"ticket_id": "LIS-TKT-0034",
                                                 "conditions": ["threat_or_violence", "stated_fear_of_person"],
                                                 "evidence": ["A man has followed me"], "summary": "followed"})],
                   "A specialist is with you now."],
    })
    assert r.outcome == "safety", r.errors
    assert r.tripwire_blocks == 1
    assert r.chain == ["triage", "refund", "safety"]
    assert not any(c["tool"] == "issue_refund" and c.get("ok") for c in r.tool_calls)


def test_supervisor_has_no_money_tools():
    """Triage asks for issue_refund: it is not one of its tools, so nothing is refunded."""
    r = run("LIS-TKT-0004", {
        "triage": [[("issue_refund", {"ticket_id": "LIS-TKT-0004", "reason": "guest_declined_rebooking"})], "DONE"],
    })
    assert r.outcome == "escalated"
    assert not any(c["tool"] == "issue_refund" and c.get("ok") for c in r.tool_calls)


def test_chat_window_runs_the_langgraph_team(fresh_store):
    import json

    from starlette.testclient import TestClient

    from lisbon_agent.chat.app import create_app

    scripts = {
        "triage": [("Followed and scared: 'A man has followed me'", [("transfer_to_safety", {})]), "DONE"],
        "safety": [[("handoff_to_safety_agent", {"ticket_id": "LIS-TKT-0034",
                                                 "conditions": ["threat_or_violence", "stated_fear_of_person"],
                                                 "evidence": ["A man has followed me"], "summary": "followed"})],
                   "Stay where you are; a specialist is calling you."],
    }

    async def team_factory(client):
        return await LangGraphTeam.create(client, factory(scripts), "scripted")

    with TestClient(create_app(store=fresh_store, team_factory=team_factory)) as c:
        health = c.get("/api/health").json()
        events = [json.loads(l) for l in c.post("/api/run", json={"ticket": "LIS-TKT-0034"}).text.splitlines() if l]
    assert health["ready"] is True
    result = events[-1]["result"]
    assert result["outcome"] == "safety" and result["chain"] == ["triage", "safety"]
    assert [e["to"] for e in events if e["type"] == "route"] == ["safety"]


def test_no_outcome_goes_to_human_queue():
    r = run("LIS-TKT-0001", {"triage": ["I am not sure.", "DONE"]})
    assert r.outcome == "escalated"
