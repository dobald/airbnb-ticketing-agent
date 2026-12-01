"""Run the Stranded guest support agent team on all 60 tickets.

    uv run python -m lisbon_agent.team.run [--concurrency 6] [--only LIS-TKT-0007,LIS-TKT-0022]
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import os
import time
from pathlib import Path

from fastmcp import Client

import lisbon_agent.mcp_server as server
from lisbon_agent.store import REPO_ROOT, TICKETS_CSV, UNSEEN_TICKETS_CSV, Store
from lisbon_agent.team import report
from lisbon_agent.team.llm import OpenRouterLLM, load_env
from lisbon_agent.team.orchestrator import Team


def engine_name() -> str:
    """LISBON_ENGINE=langgraph (default, langgraph-supervisor) or classic (hand-written loop)."""
    e = (os.environ.get("LISBON_ENGINE") or "langgraph").strip().lower()
    return "classic" if e == "classic" else "langgraph"


async def build_team(client: Client, llm: OpenRouterLLM, engine: str | None = None):
    if (engine or engine_name()) == "classic":
        return await Team.create(client, llm)
    from lisbon_agent.team.lg_team import LangGraphTeam
    return await LangGraphTeam.create(client)


async def main(concurrency: int, only: list[str] | None, out_dir: Path, tickets_csv: Path = TICKETS_CSV) -> None:
    load_env(REPO_ROOT / ".env")
    llm = OpenRouterLLM.from_env()
    if not llm.model.endswith(":free"):
        await llm.preflight()
    audit = REPO_ROOT / "out" / "audit.jsonl"
    audit.unlink(missing_ok=True)
    server._store = Store(audit_path=audit)  # fresh listings and ticket state for this run

    with open(tickets_csv, encoding="utf-8", newline="") as f:
        rows = sorted(csv.DictReader(f), key=lambda r: r["opened_at"])
    ids = [r["ticket_id"] for r in rows if not only or r["ticket_id"] in only]

    start = time.monotonic()
    done = 0

    def progress(r):
        nonlocal done
        done += 1
        print(f"[{done:>2}/{len(ids)}] {r.ticket_id} {' > '.join(r.chain):<28} -> {r.outcome}"
              f"{'  ERR ' + r.errors[0][:80] if r.errors else ''}", flush=True)

    engine = engine_name()
    print(f"Engine: {engine} · model: {llm.model} · {len(ids)} tickets", flush=True)
    try:
        async with Client(server.mcp) as client:
            team = await build_team(client, llm, engine)
            results = await team.run_all(ids, concurrency=concurrency, on_done=progress)
    finally:
        await llm.aclose()

    usage = team.usage if engine == "langgraph" else llm.usage
    meta = {
        "finished_at": report.finished_at(),
        "engine": "langgraph-supervisor" if engine == "langgraph" else "hand-written supervisor loop",
        "model": llm.model,
        "seconds": time.monotonic() - start,
        "tickets": len(ids),
        "llm_calls": usage.calls,
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "cost_usd": usage.cost_usd,
    }
    if only:
        out_dir = out_dir / "partial"
    path = report.write([r.to_dict() for r in results], meta, out_dir)
    print(f"\nReport: {path}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--concurrency", type=int, default=3)
    p.add_argument("--only", type=lambda s: [x.strip() for x in s.split(",") if x.strip()])
    p.add_argument("--out", type=Path, default=REPO_ROOT / "reports")
    p.add_argument("--unseen", action="store_true",
                   help="Run the 15 held-out 7 Dec tickets instead of the 60 incident tickets")
    a = p.parse_args()
    tickets = UNSEEN_TICKETS_CSV if a.unseen else TICKETS_CSV
    out = a.out / "unseen" if a.unseen else a.out
    asyncio.run(main(a.concurrency, a.only, out, tickets))
