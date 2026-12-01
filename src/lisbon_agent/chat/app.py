"""Local support chat window on top of the Stranded guest support agent team.

    uv run lisbon-chat        ->  http://127.0.0.1:8765

A support lead pastes a ticket (ID, CSV row, or JSON). The page streams each agent step
(NDJSON) and ends with one decision card: bed held, refund issued, handed to a real person,
or sent to the human queue. Binds to 127.0.0.1 only; the OpenRouter key stays on the server.
"""

from __future__ import annotations

import asyncio
import contextlib
import csv
import io
import json
import os
import re
from pathlib import Path

from fastmcp import Client
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, StreamingResponse
from starlette.routing import Route

import lisbon_agent.mcp_server as server
from lisbon_agent.store import REPO_ROOT, TICKETS_CSV, Store, load_ticket_rows
from lisbon_agent.team.llm import OpenRouterLLM, load_env
from lisbon_agent.team.orchestrator import Team

HOST, PORT = "127.0.0.1", 8765
INDEX = Path(__file__).with_name("index.html")
REQUIRED = ["ticket_id", "guest_name", "guest_language", "neighborhood", "bedrooms", "party_size",
            "check_in_date", "check_out_date", "nightly_price", "total_paid", "guest_requested", "guest_message"]
UNCHECKABLE = {  # needs the listings export has no field for; a person must confirm them
    "lift": r"\b(?:lift|elevator)\b", "cot": r"\b(?:cot|crib)\b", "parking": r"\bparking\b",
    "luggage storage": r"\b(?:leave (?:our |the )?bags|luggage storage|store (?:our )?bags)\b",
    "near a metro": r"\b(?:near|close to|next to|by) (?:a |the )?metro\b", "accessibility": r"\b(?:wheelchair|step-free|ground floor)\b",
}


def _csv_header() -> list[str]:
    with open(TICKETS_CSV, encoding="utf-8", newline="") as f:
        return next(csv.reader(f))


class TicketParseError(ValueError):
    pass


def parse_ticket(text: str) -> dict[str, str]:
    """Ticket ID, a CSV row (with or without header), or a JSON object -> ticket row."""
    text = (text or "").strip()
    if not text:
        raise TicketParseError("Paste a ticket ID (LIS-TKT-0007) or a ticket row.")
    if re.fullmatch(r"LIS-TKT-\d{4}", text, re.IGNORECASE):
        tid = text.upper()
        row = next((dict(r) for r in load_ticket_rows() if r["ticket_id"] == tid), None)
        if row is None:
            raise TicketParseError(f"{tid} is not in the ticket database. Paste the full ticket row instead.")
    elif text.startswith("{"):
        try:
            row = {k: str(v) for k, v in json.loads(text).items()}
        except (json.JSONDecodeError, AttributeError) as e:
            raise TicketParseError(f"Not valid JSON: {e}") from e
    else:
        rows = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
        header = _csv_header()
        if rows and rows[0] and rows[0][0].strip() == "ticket_id":
            header, rows = [c.strip() for c in rows[0]], rows[1:]
        if len(rows) != 1:
            raise TicketParseError("Paste exactly one ticket row (a header line is optional).")
        values = rows[0]
        if len(values) == len(header) - 1 and header[-1] == "expected_outcome":
            header = header[:-1]
        if len(values) != len(header):
            raise TicketParseError(f"Expected {len(header)} columns, got {len(values)}. "
                                   "Copy the whole row from the tickets CSV.")
        row = dict(zip(header, values))
    row.pop("expected_outcome", None)  # never shown to the agents or the page
    missing = [k for k in REQUIRED if not str(row.get(k, "")).strip()]
    if missing:
        raise TicketParseError(f"Missing fields: {', '.join(missing)}.")
    if not re.fullmatch(r"LIS-TKT-\d{4}", row["ticket_id"]):
        raise TicketParseError("ticket_id must look like LIS-TKT-0001.")
    return row


def uncheckable_needs(message: str) -> list[str]:
    return [name for name, rx in UNCHECKABLE.items() if re.search(rx, message or "", re.IGNORECASE)]


def create_app(llm=None, store: Store | None = None, team_factory=None) -> Starlette:
    """llm: a classic-engine model (tests). team_factory: async (client) -> team (tests).
    Otherwise the team comes from .env: LISBON_ENGINE=langgraph (default) or classic."""
    state: dict = {}

    @contextlib.asynccontextmanager
    async def lifespan(app):
        load_env(REPO_ROOT / ".env")
        server._store = store or Store(audit_path=REPO_ROOT / "out" / "chat-audit.jsonl")
        state["store"] = server._store
        state["lock"] = asyncio.Lock()
        model = llm
        has_key = bool(os.environ.get("OPENROUTER_API_KEY", "").strip())
        engine = (os.environ.get("LISBON_ENGINE") or "langgraph").strip().lower()
        async with Client(server.mcp) as client:
            if model is not None:
                state["team"], state["engine"] = await Team.create(client, model), "classic"
            elif team_factory is not None:
                state["team"], state["engine"] = await team_factory(client), "custom"
            elif has_key and engine == "classic":
                model = OpenRouterLLM.from_env()
                state["team"], state["engine"] = await Team.create(client, model), "classic"
            elif has_key:
                from lisbon_agent.team.lg_team import LangGraphTeam
                state["team"], state["engine"] = await LangGraphTeam.create(client), "langgraph-supervisor"
            else:
                state["team"], state["engine"] = None, None
            state["llm"] = model
            state["client"] = client
            yield
        if isinstance(model, OpenRouterLLM):
            await model.aclose()

    async def index(request: Request):
        return HTMLResponse(INDEX.read_text(encoding="utf-8"))

    async def health(request: Request):
        m, t = state.get("llm"), state.get("team")
        model = getattr(m, "model", None) or getattr(t, "model", None) or ("scripted" if t else None)
        return JSONResponse({"ready": t is not None, "engine": state.get("engine"), "model": model})

    async def run(request: Request):
        try:
            body = await request.json()
            row = parse_ticket(body.get("ticket", ""))
        except (TicketParseError, json.JSONDecodeError) as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        team: Team | None = state.get("team")
        if team is None:
            return JSONResponse({"error": "No model configured. Put OPENROUTER_API_KEY in .env and restart."},
                                status_code=503)
        st: Store = state["store"]
        queue: asyncio.Queue = asyncio.Queue()

        async def work():
            async with state["lock"]:
                tid = st.upsert_ticket(row)
                st.reset_ticket(tid)
                await queue.put({"type": "ticket", "ticket": {k: row.get(k, "") for k in (
                    "ticket_id", "guest_name", "guest_language", "neighborhood", "property_type", "bedrooms",
                    "party_size", "check_in_date", "check_out_date", "nightly_price", "total_paid",
                    "guest_requested", "guest_message")},
                    "uncheckable_needs": uncheckable_needs(row.get("guest_message", ""))})
                try:
                    result = await team.handle(tid, on_event=queue.put_nowait)
                    await queue.put({"type": "done", "result": result.to_dict()})
                except Exception as e:  # noqa: BLE001
                    await queue.put({"type": "error", "errors": [f"{type(e).__name__}: {e}"]})
                    await queue.put({"type": "done", "result": None})

        async def stream():
            task = asyncio.create_task(work())
            try:
                while True:
                    event = await queue.get()
                    yield json.dumps(event, ensure_ascii=False) + "\n"
                    if event["type"] == "done":
                        break
            finally:
                await task

        return StreamingResponse(stream(), media_type="application/x-ndjson")

    return Starlette(routes=[Route("/", index), Route("/api/health", health),
                             Route("/api/run", run, methods=["POST"])], lifespan=lifespan)


def main() -> None:
    import uvicorn

    print(f"Support chat window: http://{HOST}:{PORT}")
    uvicorn.run(create_app(), host=HOST, port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
