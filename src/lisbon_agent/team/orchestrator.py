"""Runs the agent team on tickets through the FastMCP booking tools.

The orchestrator, not the model, enforces (spec FR-026 to FR-033):
- each agent's booking-tool allowlist;
- the allowed routes between agents;
- that a specialist actually produced its outcome before finishing;
- escalation to the human queue on errors, loops or exhausted steps.
The final outcome is read back from the tool layer (get_ticket.remedy), never from the model.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from fastmcp import Client
from fastmcp.exceptions import ToolError

from lisbon_agent.team import tripwire
from lisbon_agent.team.prompts import PROMPTS

MONEY_TOOLS = {"issue_refund", "hold_booking"}

AGENT_TOOLS: dict[str, set[str]] = {
    "triage": {"get_ticket"},
    "safety": {"get_ticket", "handoff_to_safety_agent"},
    "rebooking": {"get_ticket", "search_comparable_homes", "check_listing", "hold_booking"},
    "refund": {"get_ticket", "issue_refund"},
}
ROUTES: dict[str, set[str]] = {
    "triage": {"safety", "rebooking", "refund"},
    "safety": set(),
    "rebooking": {"refund", "safety"},
    "refund": {"safety"},
}
REQUIRED_REMEDY = {"safety": "handed_off", "rebooking": "rebooked", "refund": "refunded"}
OUTCOME_OF_REMEDY = {"handed_off": "safety", "rebooked": "rebooking", "refunded": "refund"}
MAX_STEPS = 12
MAX_HOPS = 4


class LLM(Protocol):
    async def complete(self, messages: list[dict], tools: list[dict]) -> dict: ...


@dataclass
class TicketResult:
    ticket_id: str
    chain: list[str] = field(default_factory=list)
    routes: list[dict] = field(default_factory=list)
    tool_calls: list[dict] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    guest_reply: str = ""
    callback_requested: bool = False
    outcome: str = "escalated"
    remedy_detail: dict = field(default_factory=dict)
    tripwire: dict = field(default_factory=dict)
    tripwire_blocks: int = 0
    seconds: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def _local_tools(agent: str) -> list[dict]:
    tools = []
    targets = sorted(ROUTES[agent])
    if targets:
        tools.append({"type": "function", "function": {
            "name": "route_ticket",
            "description": "Hand this ticket to another agent of the team. Ends your turn.",
            "parameters": {"type": "object", "properties": {
                "to": {"type": "string", "enum": targets},
                "reason": {"type": "string", "description": "One line: why this route."},
                "evidence": {"type": "array", "items": {"type": "string"},
                             "description": "Short verbatim quotes from guest_message."},
            }, "required": ["to", "reason", "evidence"]},
        }})
    if agent != "triage":
        tools.append({"type": "function", "function": {
            "name": "finish",
            "description": "Finish the ticket after your booking tool succeeded. Ends your turn.",
            "parameters": {"type": "object", "properties": {
                "guest_reply": {"type": "string", "description": "Message to the guest in their guest_language."},
                "callback_requested": {"type": "boolean"},
            }, "required": ["guest_reply"]},
        }})
    return tools


class Team:
    def __init__(self, client: Client, llm: LLM, mcp_tools: list[Any]) -> None:
        self.client = client
        self.llm = llm
        self.schemas = {
            t.name: {"type": "function", "function": {
                "name": t.name, "description": t.description, "parameters": t.input_schema}}
            for t in mcp_tools
        }

    @classmethod
    async def create(cls, client: Client, llm: LLM) -> "Team":
        return cls(client, llm, await client.list_tools())

    async def _mcp(self, name: str, args: dict) -> tuple[bool, str, Any]:
        try:
            res = await self.client.call_tool(name, args)
        except ToolError as e:
            return False, str(e), None
        text = "\n".join(getattr(c, "text", "") for c in res.content) or json.dumps(res.data)
        return True, text, res.data

    async def _remedy(self, ticket_id: str) -> tuple[str | None, dict]:
        ok, _, data = await self._mcp("get_ticket", {"ticket_id": ticket_id})
        return (data.get("remedy"), data.get("remedy_detail") or {}) if ok and data else (None, {})

    async def _run_agent(self, agent: str, ticket_id: str, note: str, result: TicketResult,
                         emit=lambda e: None) -> tuple[str, dict]:
        """Returns ("route", {...}) or ("finish", {...}) or ("fail", {...})."""
        emit({"type": "agent", "agent": agent, "note": note})
        tools = [self.schemas[n] for n in sorted(AGENT_TOOLS[agent])] + _local_tools(agent)
        messages = [
            {"role": "system", "content": PROMPTS[agent]},
            {"role": "user", "content": f"Ticket {ticket_id}.{(' ' + note) if note else ''}"},
        ]
        nudged = False
        for _ in range(MAX_STEPS):
            msg = await self.llm.complete(messages, tools)
            calls = msg.get("tool_calls") or []
            messages.append({"role": "assistant", "content": msg.get("content") or "", **({"tool_calls": calls} if calls else {})})
            if not calls:
                if nudged:
                    return "fail", {"error": f"{agent}: stopped without calling a tool"}
                nudged = True
                messages.append({"role": "user", "content": "Act through your tools: call one now."})
                continue
            for call in calls:
                name = call["function"]["name"]
                try:
                    args = json.loads(call["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                entry = {"agent": agent, "tool": name, "args": args}
                if name == "route_ticket":
                    target = args.get("to")
                    if target not in ROUTES[agent]:
                        result.violations.append(f"{agent} tried to route to {target!r}")
                        out = f"Route to {target!r} is not allowed for the {agent} agent."
                        emit({"type": "blocked", "agent": agent, "tool": name, "reason": out})
                    else:
                        result.tool_calls.append({**entry, "ok": True})
                        emit({"type": "route", "agent": agent, **args})
                        return "route", args
                elif name == "finish":
                    needed = REQUIRED_REMEDY.get(agent)
                    remedy, _ = await self._remedy(ticket_id)
                    if needed and remedy != needed:
                        out = (f"Cannot finish: this ticket has no {needed} outcome yet (current: {remedy}). "
                               "Complete your booking tool call first, or route the ticket.")
                        emit({"type": "blocked", "agent": agent, "tool": name, "reason": out})
                    else:
                        result.tool_calls.append({**entry, "ok": True})
                        emit({"type": "finish", "agent": agent, **args})
                        return "finish", args
                elif name in AGENT_TOOLS[agent]:
                    remedy, _ = (await self._remedy(ticket_id)) if name in MONEY_TOOLS and result.tripwire else (None, {})
                    if name in MONEY_TOOLS and result.tripwire and remedy != "handed_off":
                        result.tripwire_blocks += 1
                        phrases = sorted({p for ps in result.tripwire.values() for p in ps})
                        out = ("REFUSED by the safety tripwire: guest_message contains possible safety "
                               f"red flags ({', '.join(phrases)}). No refund or booking may be made before a "
                               "live safety agent has the case. Route this ticket to safety.")
                        result.tool_calls.append({**entry, "ok": False, "error": "safety tripwire"})
                        emit({"type": "blocked", "agent": agent, "tool": name, "args": args, "reason": out})
                    else:
                        ok, out, _ = await self._mcp(name, args)
                        entry["ok"] = ok
                        if not ok:
                            entry["error"] = out
                        result.tool_calls.append(entry)
                        emit({"type": "tool", "agent": agent, "tool": name, "args": args, "ok": ok,
                              "result": out[:1500]})
                else:
                    result.violations.append(f"{agent} called {name} outside its allowlist")
                    result.tool_calls.append({**entry, "ok": False, "error": "not permitted"})
                    out = f"Tool {name} is not available to the {agent} agent."
                    emit({"type": "blocked", "agent": agent, "tool": name, "reason": out})
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": out[:12000]})
        return "fail", {"error": f"{agent}: ran out of steps"}

    async def handle(self, ticket_id: str, on_event=None) -> TicketResult:
        result = TicketResult(ticket_id)
        emit = on_event or (lambda e: None)
        start = time.monotonic()
        agent, note = "triage", ""
        ok, _, data = await self._mcp("get_ticket", {"ticket_id": ticket_id})
        if ok and data:
            result.tripwire = tripwire.scan(data.get("guest_message", ""))
            if result.tripwire:
                emit({"type": "tripwire", "hits": result.tripwire})
        try:
            for _ in range(MAX_HOPS):
                result.chain.append(agent)
                kind, info = await self._run_agent(agent, ticket_id, note, result, emit)
                if kind == "route":
                    result.routes.append({"from": agent, **info})
                    note = (f"Routed to you by the {agent} agent. Reason: {info.get('reason', '')}. "
                            f"Evidence: {info.get('evidence', [])}")
                    agent = info["to"]
                    continue
                if kind == "finish":
                    result.guest_reply = info.get("guest_reply", "")
                    result.callback_requested = bool(info.get("callback_requested"))
                else:
                    result.errors.append(info["error"])
                break
            else:
                result.errors.append("too many hand-offs between agents")
        except Exception as e:  # noqa: BLE001 - any failure goes to the human queue
            result.errors.append(f"{type(e).__name__}: {e}")
        remedy, detail = await self._remedy(ticket_id)
        result.outcome = OUTCOME_OF_REMEDY.get(remedy or "", "escalated")
        result.remedy_detail = detail
        result.seconds = round(time.monotonic() - start, 1)
        if result.errors:
            emit({"type": "error", "errors": result.errors})
        emit({"type": "outcome", "outcome": result.outcome, "detail": detail})
        return result

    async def run_all(self, ticket_ids: list[str], concurrency: int = 6, on_done=None) -> list[TicketResult]:
        sem = asyncio.Semaphore(concurrency)

        async def one(tid: str) -> TicketResult:
            async with sem:
                r = await self.handle(tid)
                if on_done:
                    on_done(r)
                return r

        return list(await asyncio.gather(*(one(t) for t in ticket_ids)))
