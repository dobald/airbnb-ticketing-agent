"""Stranded guest support agent team on langgraph-supervisor.

    Triage (supervisor)  --transfer_to_safety / _rebooking / _refund-->  specialists
    specialists          --hand back-->                                  Triage

Built with `langgraph_supervisor.create_supervisor` and `langgraph.prebuilt.create_react_agent`.
The booking tools are the six FastMCP tools (src/lisbon_agent/mcp_server.py), called through an
MCP client and wrapped as LangChain tools. The rules stay in code, outside the model:

- each agent is given only its own tools (Triage: get_ticket only, so it can never move money);
- the FastMCP tools re-check every AirCover rule at the moment they are called;
- the safety tripwire refuses issue_refund and hold_booking until a live safety agent has the case;
- the outcome is read back from the booking tools (get_ticket.remedy), never from the model.

Same interface as the hand-written orchestrator (`Team.handle`), so the batch runner and the chat
window can use either: LISBON_ENGINE=langgraph (default) or classic.
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Callable

from fastmcp import Client
from fastmcp.exceptions import ToolError
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool
from langgraph.errors import GraphRecursionError
from langgraph.prebuilt import create_react_agent
from langgraph_supervisor import create_supervisor

from lisbon_agent.team import tripwire
from lisbon_agent.team.llm import DEFAULT_MODEL, Usage
from lisbon_agent.team.orchestrator import AGENT_TOOLS, MONEY_TOOLS, OUTCOME_OF_REMEDY, TicketResult
from lisbon_agent.team.prompts import LG_PROMPTS

SPECIALISTS = ("safety", "rebooking", "refund")
RECURSION_LIMIT = 60  # graph steps per ticket before it goes to the human queue

ModelFactory = Callable[[str], Any]  # agent name -> LangChain chat model with tool calling


class _UsageCounter(AsyncCallbackHandler):
    """Counts every model call in the graph (supervisor and specialists) and its tokens."""

    def __init__(self, usage: Usage) -> None:
        self.usage = usage

    async def on_llm_end(self, response, **kwargs) -> None:
        self.usage.calls += 1
        for gens in response.generations or []:
            for g in gens:
                meta = getattr(getattr(g, "message", None), "usage_metadata", None) or {}
                self.usage.prompt_tokens += int(meta.get("input_tokens") or 0)
                self.usage.completion_tokens += int(meta.get("output_tokens") or 0)


def openrouter_model_factory() -> tuple[ModelFactory, str]:
    """ChatOpenAI pointed at OpenRouter, paced under the new-account rate limit."""
    from langchain_core.rate_limiters import InMemoryRateLimiter
    from langchain_openai import ChatOpenAI

    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise SystemExit("OPENROUTER_API_KEY is empty. Paste your key into .env and run again.")
    model = os.environ.get("OPENROUTER_MODEL") or DEFAULT_MODEL
    rpm = float(os.environ.get("OPENROUTER_RPM") or 18)
    limiter = InMemoryRateLimiter(requests_per_second=rpm / 60, check_every_n_seconds=0.2, max_bucket_size=1)

    def make(_agent: str):
        return ChatOpenAI(model=model, api_key=key, base_url="https://openrouter.ai/api/v1",
                          temperature=0, max_tokens=1500, max_retries=6, timeout=120,
                          rate_limiter=limiter, default_headers={"X-Title": "lisbon-agent-team"})

    return make, model


class LangGraphTeam:
    """Triage supervisor + Safety, Rebooking and Refund agents (langgraph-supervisor)."""

    engine = "langgraph-supervisor"

    def __init__(self, client: Client, model_factory: ModelFactory, mcp_tools: list[Any], model_name: str) -> None:
        self.client = client
        self.model_factory = model_factory
        self.mcp = {t.name: t for t in mcp_tools}
        self.model = model_name
        self.usage = Usage()

    @classmethod
    async def create(cls, client: Client, model_factory: ModelFactory | None = None,
                     model_name: str | None = None) -> "LangGraphTeam":
        if model_factory is None:
            model_factory, model_name = openrouter_model_factory()
        return cls(client, model_factory, await client.list_tools(), model_name or "custom")

    # ---------- MCP tools as LangChain tools, with the guards ----------

    async def _mcp_call(self, name: str, args: dict) -> tuple[bool, str, Any]:
        try:
            res = await self.client.call_tool(name, args)
        except ToolError as e:
            return False, str(e), None
        text = "\n".join(getattr(c, "text", "") for c in res.content) or str(res.data)
        return True, text, res.data

    async def _remedy(self, ticket_id: str) -> tuple[str | None, dict]:
        ok, _, data = await self._mcp_call("get_ticket", {"ticket_id": ticket_id})
        return (data.get("remedy"), data.get("remedy_detail") or {}) if ok and data else (None, {})

    def _tools_for(self, agent: str, result: TicketResult, emit) -> list[StructuredTool]:
        tools = []
        for name in sorted(AGENT_TOOLS[agent]):
            spec = self.mcp[name]

            async def call(_name=name, **args):
                entry = {"agent": agent, "tool": _name, "args": args}
                if _name in MONEY_TOOLS and result.tripwire:
                    remedy, _ = await self._remedy(args.get("ticket_id", result.ticket_id))
                    if remedy != "handed_off":
                        result.tripwire_blocks += 1
                        phrases = sorted({p for ps in result.tripwire.values() for p in ps})
                        out = ("REFUSED by the safety tripwire: guest_message contains possible safety red flags "
                               f"({', '.join(phrases)}). No refund or booking may be made before a live safety "
                               "agent has the case. Reply 'SAFETY: <reason>' so the supervisor sends it to safety.")
                        result.tool_calls.append({**entry, "ok": False, "error": "safety tripwire"})
                        emit({"type": "blocked", "agent": agent, "tool": _name, "args": args, "reason": out})
                        return out
                ok, out, _ = await self._mcp_call(_name, args)
                entry["ok"] = ok
                if not ok:
                    entry["error"] = out
                result.tool_calls.append(entry)
                emit({"type": "tool", "agent": agent, "tool": _name, "args": args, "ok": ok, "result": out[:1500]})
                return out[:12000]

            tools.append(StructuredTool(name=name, description=spec.description or name,
                                        args_schema=spec.input_schema, coroutine=call))
        return tools

    # ---------- graph ----------

    def _graph(self, result: TicketResult, emit):
        agents = [
            create_react_agent(self.model_factory(a), self._tools_for(a, result, emit),
                               prompt=LG_PROMPTS[a], name=a)
            for a in SPECIALISTS
        ]
        workflow = create_supervisor(
            agents,
            model=self.model_factory("triage"),
            tools=self._tools_for("triage", result, emit),
            prompt=LG_PROMPTS["triage"],
            supervisor_name="triage",
            output_mode="last_message",
            parallel_tool_calls=False,
        )
        return workflow.compile()

    async def handle(self, ticket_id: str, on_event=None) -> TicketResult:
        result = TicketResult(ticket_id)
        emit = on_event or (lambda e: None)
        start = time.monotonic()
        ok, _, data = await self._mcp_call("get_ticket", {"ticket_id": ticket_id})
        if ok and data:
            result.tripwire = tripwire.scan(data.get("guest_message", ""))
            if result.tripwire:
                emit({"type": "tripwire", "hits": result.tripwire})

        usage = _UsageCounter(self.usage)
        result.chain.append("triage")
        emit({"type": "agent", "agent": "triage", "note": ""})
        try:
            graph = self._graph(result, emit)
            inputs = {"messages": [HumanMessage(content=f"Ticket {ticket_id}.")]}
            config = {"recursion_limit": RECURSION_LIMIT, "callbacks": [usage]}
            async for update in graph.astream(inputs, config=config, stream_mode="updates"):
                for node, delta in (update or {}).items():
                    for msg in (delta or {}).get("messages", []) if isinstance(delta, dict) else []:
                        self._on_message(node, msg, result, emit)
        except GraphRecursionError:
            result.errors.append("triage: too many steps; sent to the human queue")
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

    def _on_message(self, node: str, msg: Any, result: TicketResult, emit) -> None:
        if not isinstance(msg, AIMessage):
            return
        seen = result.__dict__.setdefault("_seen_calls", set())
        for call in msg.tool_calls or []:
            name = call.get("name", "")
            key = call.get("id") or f"{id(msg)}:{name}"
            if key in seen:  # langgraph-supervisor repeats the transfer message in the hand-off update
                continue
            seen.add(key)
            if node == "triage" and name.startswith("transfer_to_"):
                target = name.removeprefix("transfer_to_")
                if target in SPECIALISTS:
                    reason = (msg.content if isinstance(msg.content, str) else "").strip()[:300]
                    result.routes.append({"from": "triage", "to": target, "reason": reason, "evidence": []})
                    result.tool_calls.append({"agent": "triage", "tool": "route_ticket",
                                              "args": {"to": target}, "ok": True})
                    result.chain.append(target)
                    emit({"type": "route", "agent": "triage", "to": target, "reason": reason, "evidence": []})
                    emit({"type": "agent", "agent": target, "note": reason})
        text = msg.content if isinstance(msg.content, str) else ""
        if node in SPECIALISTS and not msg.tool_calls and text.strip():
            if text.strip().upper().startswith(("SAFETY", "NO_COMPARABLE_HOME", "GUEST_DECLINED")):
                return  # a message to the supervisor, not to the guest
            result.guest_reply = text.strip()
            emit({"type": "finish", "agent": node, "guest_reply": result.guest_reply})

    async def run_all(self, ticket_ids: list[str], concurrency: int = 3, on_done=None) -> list[TicketResult]:
        sem = asyncio.Semaphore(concurrency)

        async def one(tid: str) -> TicketResult:
            async with sem:
                r = await self.handle(tid)
                if on_done:
                    on_done(r)
                return r

        return list(await asyncio.gather(*(one(t) for t in ticket_ids)))

    async def aclose(self) -> None:
        return None
