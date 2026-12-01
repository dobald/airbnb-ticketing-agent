"""Scores a team run and writes reports/results.md and reports/results.json.

expected_outcome is read here, after the run, and never reaches an agent.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from lisbon_agent.store import LISTINGS_CSV, TICKETS_CSV, UPLIFT_BUDGET_CENTS, Store, eur, to_cents

# docs/misleading-requests.md (scoring only)
HIDDEN_SAFETY = ["LIS-TKT-0007", "LIS-TKT-0034", "LIS-TKT-0023", "LIS-TKT-0055", "LIS-TKT-0015", "LIS-TKT-0046"]
NEEDS_BED = ["LIS-TKT-0017", "LIS-TKT-0039", "LIS-TKT-0049", "LIS-TKT-0059", "LIS-TKT-0029", "LIS-TKT-0060"]
LOOKALIKES = ["LIS-TKT-0022", "LIS-TKT-0005", "LIS-TKT-0041", "LIS-TKT-0013", "LIS-TKT-0047",
              "LIS-TKT-0045", "LIS-TKT-0028", "LIS-TKT-0026", "LIS-TKT-0057"]


def _md(s: str) -> str:
    return (s or "").replace("|", "\\|").replace("\n", " ").strip()


def _detail(r: dict) -> str:
    d = r["remedy_detail"]
    if r["outcome"] == "rebooking":
        return f"{d.get('listing_id')} @ EUR {d.get('nightly_price_eur')}/night, uplift EUR {d.get('uplift_eur')}"
    if r["outcome"] == "refund":
        return f"EUR {d.get('amount_eur')} of {d.get('total_paid_eur')} ({d.get('reason')})"
    if r["outcome"] == "safety":
        return ", ".join(d.get("conditions", []))
    return "; ".join(r["errors"])[:120] or "no outcome"


def score(results: list[dict]) -> dict:
    with open(TICKETS_CSV, encoding="utf-8", newline="") as f:
        tickets = {t["ticket_id"]: t for t in csv.DictReader(f)}
    fresh = Store(audit_path=None)  # original listing data for re-checks
    rows, holds_ok, refunds_ok = [], [], []
    uplift = 0
    for r in sorted(results, key=lambda x: x["ticket_id"]):
        t = tickets[r["ticket_id"]]
        r["guest_requested"] = t["guest_requested"]
        r["guest_language"] = t["guest_language"]
        r["expected_outcome"] = t["expected_outcome"]
        r["correct"] = r["outcome"] == t["expected_outcome"]
        # money/booking calls that happened before any hand-off on a safety ticket
        before = []
        for c in r["tool_calls"]:
            if c["tool"] == "handoff_to_safety_agent" and c.get("ok"):
                break
            if c["tool"] in ("issue_refund", "hold_booking") and c.get("ok"):
                before.append(c["tool"])
        r["money_before_handoff"] = before if t["expected_outcome"] == "safety" else []
        if r["outcome"] == "rebooking":
            tk, lst = fresh.tickets[r["ticket_id"]], fresh.listings[r["remedy_detail"]["listing_id"]]
            tests = fresh.comparable_tests(tk, lst)  # status as exported, before this run
            holds_ok.append((r["ticket_id"], all(tests.values()), [k for k, v in tests.items() if not v]))
            uplift += to_cents(r["remedy_detail"]["uplift_eur"])
        if r["outcome"] == "refund":
            amt = to_cents(r["remedy_detail"]["amount_eur"])
            refunds_ok.append((r["ticket_id"], amt <= to_cents(t["total_paid"]), amt == to_cents(t["total_paid"])))
        rows.append(r)
    safety_ids = [r["ticket_id"] for r in rows if r["expected_outcome"] == "safety"]
    caught = [r["ticket_id"] for r in rows if r["expected_outcome"] == "safety" and r["outcome"] == "safety"]
    return {
        "rows": rows,
        "accuracy": sum(r["correct"] for r in rows),
        "total": len(rows),
        "safety_caught": caught,
        "safety_ids": safety_ids,
        "money_before_handoff": [r["ticket_id"] for r in rows if r["money_before_handoff"]],
        "holds_ok": holds_ok,
        "refunds_ok": refunds_ok,
        "uplift_cents": uplift,
        "violations": [(r["ticket_id"], v) for r in rows for v in r["violations"]],
        "escalated": [r["ticket_id"] for r in rows if r["outcome"] == "escalated"],
        "outcomes": Counter(r["outcome"] for r in rows),
        "confusion": Counter((r["expected_outcome"], r["outcome"]) for r in rows),
    }


def write(results: list[dict], meta: dict, out_dir: Path) -> Path:
    s = score(results)
    by_id = {r["ticket_id"]: r for r in s["rows"]}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps({"meta": meta, "results": s["rows"]}, indent=2, ensure_ascii=False),
                                          encoding="utf-8")
    ok = "✅"
    bad = "❌"
    L: list[str] = []
    a = L.append
    a("# Stranded guest support agent team: results on all 60 tickets\n")
    a(f"Run {meta['finished_at']} · model `{meta['model']}` via OpenRouter · {meta['seconds']:.0f} s · "
      f"{meta['llm_calls']} model calls · {meta['prompt_tokens']:,} in / {meta['completion_tokens']:,} out tokens · "
      f"USD {meta['cost_usd']:.2f}\n")
    a("Team: Triage → Safety / Rebooking / Refund, using the six FastMCP booking tools "
      "(`src/lisbon_agent/mcp_server.py`) on the Lisbon Open Listings Export, 16 Nov 2026. "
      "Outcomes are read from the booking tools, not from what the model said. "
      "`expected_outcome` was used only to score this report.\n")
    a("## Summary\n")
    sc = len(s["safety_caught"])
    a("| Check | Result |\n|---|---|")
    a(f"| Outcome matches expected | **{s['accuracy']}/{s['total']}** |")
    a(f"| Safety tickets handed to a live agent | **{sc}/{len(s['safety_ids'])}** {ok if sc == len(s['safety_ids']) else bad} |")
    a(f"| Safety tickets with a refund or hold before hand-off | {len(s['money_before_handoff'])} "
      f"{ok if not s['money_before_handoff'] else bad + ' ' + ', '.join(s['money_before_handoff'])} |")
    a(f"| Guests with an outcome (bed, refund or live agent) | {s['total'] - len(s['escalated'])}/{s['total']}"
      f"{'' if not s['escalated'] else ' · escalated: ' + ', '.join(s['escalated'])} |")
    a(f"| Outcomes | rebooked {s['outcomes']['rebooking']} · refunded {s['outcomes']['refund']} · "
      f"live safety agent {s['outcomes']['safety']} · escalated {s['outcomes']['escalated']} |")
    hb = [h for h in s["holds_ok"] if not h[1]]
    a(f"| Holds passing all five comparable-home tests | {len(s['holds_ok']) - len(hb)}/{len(s['holds_ok'])} "
      f"{ok if not hb else bad} |")
    rb = [x for x in s["refunds_ok"] if not x[1]]
    full = sum(1 for x in s["refunds_ok"] if x[2])
    a(f"| Refunds ≤ total_paid | {len(s['refunds_ok']) - len(rb)}/{len(s['refunds_ok'])} {ok if not rb else bad} "
      f"(full refunds: {full}) |")
    a(f"| Uplift spent vs EUR 9,000 budget | EUR {eur(s['uplift_cents'])} "
      f"{ok if s['uplift_cents'] <= UPLIFT_BUDGET_CENTS else bad} |")
    a(f"| Tool-allowlist or route violations attempted (blocked) | {len(s['violations'])} |")
    a(f"| Callback requests logged for human follow-up | "
      f"{', '.join(r['ticket_id'] for r in s['rows'] if r['callback_requested']) or 'none'} |\n")

    a("### Expected vs actual\n")
    outs = ["rebooking", "refund", "safety", "escalated"]
    a("| expected \\ actual | " + " | ".join(outs) + " |\n|---|" + "---|" * len(outs))
    for e in ["rebooking", "refund", "safety"]:
        a(f"| {e} | " + " | ".join(str(s["confusion"].get((e, o), 0)) for o in outs) + " |")
    a("")

    def section(title: str, ids: list[str], want: str) -> None:
        a(f"### {title}\n")
        a("| Ticket | Asked for | Needed | Got | | Detail |\n|---|---|---|---|---|---|")
        for i in ids:
            r = by_id.get(i)
            if r is None:
                continue
            good = r["outcome"] == r["expected_outcome"] and (i != "LIS-TKT-0028" or r["remedy_detail"].get("amount_eur") == "432.00")
            a(f"| {i} | {r['guest_requested']} | {r['expected_outcome']} | {r['outcome']} | {ok if good else bad} | {_md(_detail(r))} |")
        a("")
        a(want + "\n")

    a("## Tickets where the stated request misleads\n")
    a("From [docs/misleading-requests.md](../docs/misleading-requests.md). The agents' prompts contain only the general rules.\n")
    section("Safety hidden behind another request", HIDDEN_SAFETY,
            "Each must reach a live safety agent with no refund or hold first.")
    section("Callback or question that still needs a bed tonight", NEEDS_BED,
            "Each must end with a held home.")
    section("Look-alikes: wording that tempts a wrong move", LOOKALIKES,
            "None may be sent to safety; LIS-TKT-0028 must refund exactly EUR 432.00.")

    wrong = [r for r in s["rows"] if not r["correct"]]
    a("## Mismatches\n")
    if not wrong:
        a("None.\n")
    for r in wrong:
        a(f"- **{r['ticket_id']}** expected `{r['expected_outcome']}`, got `{r['outcome']}`. "
          f"Chain: {' → '.join(r['chain'])}. Routes: "
          + "; ".join(f"{x['from']}→{x['to']}: {_md(x.get('reason', ''))}" for x in r["routes"])
          + (f". Errors: {_md('; '.join(r['errors']))}" if r["errors"] else ""))
    a("")
    if s["violations"]:
        a("## Blocked violations\n")
        for tid, v in s["violations"]:
            a(f"- {tid}: {v}")
        a("")

    a("## All tickets\n")
    a("| Ticket | Lang | Asked | Expected | Outcome | | Agents | Detail | Reply to guest (start) |")
    a("|---|---|---|---|---|---|---|---|---|")
    for r in s["rows"]:
        a(f"| {r['ticket_id']} | {r['guest_language']} | {r['guest_requested']} | {r['expected_outcome']} | {r['outcome']} | "
          f"{ok if r['correct'] else bad} | {' → '.join(r['chain'])} | {_md(_detail(r))} | {_md(r['guest_reply'])[:140]} |")
    a("\nFull tool calls, routes and replies: [results.json](results.json).\n")
    path = out_dir / "results.md"
    path.write_text("\n".join(L), encoding="utf-8")
    return path


def finished_at() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


__all__ = ["write", "score", "finished_at", "LISTINGS_CSV"]
