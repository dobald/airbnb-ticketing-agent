"""Ticket and listing records plus the AirCover policy checks.

Pure Python, no MCP. The FastMCP server in ``mcp_server.py`` wraps these
functions. All money is integer euro cents. Source of the rules:
``docs/aircover-rebooking-and-refund-rules.md``.
"""

from __future__ import annotations

import csv
import json
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"
TICKETS_CSV = DATA_DIR / "airbnb_lisbon_stranded_guest_tickets_2026-11-16.csv"  # the 60 incident tickets
UNSEEN_TICKETS_CSV = DATA_DIR / "airbnb_lisbon_stranded_guest_tickets_2026-12-07_unseen.csv"  # 15 held-out
TICKET_FILES = [TICKETS_CSV, UNSEEN_TICKETS_CSV]  # the ticket database the tools and chat window read
LISTINGS_CSV = DATA_DIR / "airbnb_lisbon_open_listings_2026-11-16.csv"

PRICE_CEILING_PCT = 120  # comparable-home price test
UPLIFT_BUDGET_CENTS = 900_000  # EUR 9,000 for the whole incident
CANCEL_WINDOW_DAYS = 30
SAFETY_CONDITIONS = (
    "injury_or_medical_need",
    "threat_or_violence",
    "nowhere_safe_to_wait",
    "unaccompanied_minor",
    "stated_fear_of_person",
)
REFUND_REASONS = ("guest_declined_rebooking", "no_comparable_home")

# research.md R6 (assumption, pending confirmation)
NEIGHBOURS: dict[str, set[str]] = {
    "Alfama": {"Baixa", "Graca", "Mouraria"},
    "Baixa": {"Alfama", "Chiado", "Mouraria"},
    "Chiado": {"Baixa", "Bairro Alto"},
    "Bairro Alto": {"Chiado", "Principe Real"},
    "Principe Real": {"Bairro Alto", "Estrela"},
    "Estrela": {"Principe Real", "Lapa", "Campo de Ourique", "Santos", "Alcantara"},
    "Graca": {"Alfama", "Mouraria"},
    "Belem": {"Alcantara"},
    "Alcantara": {"Belem", "Estrela", "Santos"},
    "Parque das Nacoes": {"Olivais", "Moscavide"},
}


def load_ticket_rows(files: list[Path] | None = None) -> list[dict[str, str]]:
    """All ticket rows from the database files, in file order. Ticket IDs must be unique."""
    rows: list[dict[str, str]] = []
    for path in files or TICKET_FILES:
        if not Path(path).exists():
            continue
        with open(path, encoding="utf-8", newline="") as f:
            rows.extend(csv.DictReader(f))
    ids = [r["ticket_id"] for r in rows]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise ValueError(f"Duplicate ticket_id across ticket files: {', '.join(dupes)}")
    return rows


class PolicyViolation(Exception):
    """A call that the AirCover rules forbid. Never silently corrected."""


def to_cents(value: str | float | Decimal) -> int:
    return int((Decimal(str(value)) * 100).quantize(Decimal("1")))


def eur(cents: int) -> str:
    return f"{Decimal(cents) / 100:.2f}"


def _ts(value: str) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


@dataclass
class Ticket:
    row: dict[str, str]

    @property
    def id(self) -> str:
        return self.row["ticket_id"]

    @property
    def check_in(self) -> date:
        return date.fromisoformat(self.row["check_in_date"])

    @property
    def check_out(self) -> date:
        return date.fromisoformat(self.row["check_out_date"])

    @property
    def nights(self) -> int:
        return (self.check_out - self.check_in).days

    @property
    def nightly_cents(self) -> int:
        return to_cents(self.row["nightly_price"])

    @property
    def total_paid_cents(self) -> int:
        return to_cents(self.row["total_paid"])

    @property
    def party_size(self) -> int:
        return int(self.row["party_size"])

    @property
    def bedrooms(self) -> int:
        return int(self.row["bedrooms"])


@dataclass
class Listing:
    row: dict[str, str]

    @property
    def id(self) -> str:
        return self.row["listing_id"]

    @property
    def nightly_cents(self) -> int:
        return to_cents(self.row["nightly_price"])

    @property
    def status(self) -> str:
        return self.row["status"]


@dataclass
class TicketState:
    remedy: str | None = None  # "rebooked" | "refunded" | "handed_off"
    detail: dict = field(default_factory=dict)


class Store:
    def __init__(
        self,
        tickets_csv: Path | list[Path] | None = None,
        listings_csv: Path = LISTINGS_CSV,
        audit_path: Path | None = None,
    ) -> None:
        files = TICKET_FILES if tickets_csv is None else (
            tickets_csv if isinstance(tickets_csv, list) else [tickets_csv])
        rows = load_ticket_rows(files)
        for r in rows:
            r.pop("expected_outcome", None)  # evaluation label, never shown to agents
        self.tickets = {r["ticket_id"]: Ticket(r) for r in rows}
        with open(listings_csv, encoding="utf-8", newline="") as f:
            self.listings = {r["listing_id"]: Listing(r) for r in csv.DictReader(f)}
        self.state = {tid: TicketState() for tid in self.tickets}
        self.uplift_spent_cents = 0
        self.audit_path = audit_path
        self._lock = threading.Lock()

    # ---------- chat window helpers ----------

    def upsert_ticket(self, row: dict[str, str]) -> str:
        """Add or replace a pasted ticket. The evaluation label is always dropped."""
        row = {k: (v or "").strip() for k, v in row.items() if k != "expected_outcome"}
        tid = row["ticket_id"]
        with self._lock:
            self.tickets[tid] = Ticket(row)
            self.state.setdefault(tid, TicketState())
        return tid

    def reset_ticket(self, ticket_id: str) -> None:
        """Undo a ticket's remedy so it can be run again (releases a held home)."""
        with self._lock:
            s = self.state.get(ticket_id)
            if s and s.remedy == "rebooked":
                lst = self.listings.get(s.detail.get("listing_id", ""))
                if lst is not None:
                    lst.row["status"] = "available"
                self.uplift_spent_cents -= to_cents(s.detail.get("uplift_eur", "0"))
            self.state[ticket_id] = TicketState()

    # ---------- lookups ----------

    def ticket(self, ticket_id: str) -> Ticket:
        t = self.tickets.get(ticket_id)
        if t is None:
            raise PolicyViolation(f"Unknown ticket_id {ticket_id!r}.")
        return t

    def listing(self, listing_id: str) -> Listing:
        if not ("LST-100001" <= listing_id <= "LST-100450"):
            raise PolicyViolation(
                f"{listing_id!r} is not an open listing. Rebookings must name LST-100001 to LST-100450; "
                "original listings LST-200001 to LST-200060 are never valid."
            )
        lst = self.listings.get(listing_id)
        if lst is None:
            raise PolicyViolation(f"Unknown listing_id {listing_id!r}.")
        return lst

    # ---------- policy ----------

    def qualification(self, t: Ticket) -> dict:
        cancelled = _ts(t.row["host_cancelled_at"])
        last_reply = _ts(t.row["host_last_reply_at"])
        contact = _ts(t.row["opened_at"])
        check_in = datetime.combine(t.check_in, datetime.min.time(), tzinfo=timezone.utc)
        cancelled_in_window = bool(
            cancelled and check_in - timedelta(days=CANCEL_WINDOW_DAYS) <= cancelled <= check_in + timedelta(days=1)
        )
        host_unreachable = last_reply is None or (contact is not None and last_reply <= contact)
        return {
            "host_cancelled_within_30_days": cancelled_in_window,
            "host_unreachable_by_fields": host_unreachable,
            "no_working_access": "read guest_message",
            "qualifies_by_fields": cancelled_in_window or host_unreachable,
        }

    def ceiling_cents(self, t: Ticket) -> int:
        # floor of 1.20 x original; listing passes when listing*100 <= original*120
        return t.nightly_cents * PRICE_CEILING_PCT // 100

    def comparable_tests(self, t: Ticket, lst: Listing) -> dict[str, bool]:
        return {
            "dates_covered": lst.row["available_from"] <= t.row["check_in_date"]
            and lst.row["available_to"] >= t.row["check_out_date"],
            "fits_party": int(lst.row["max_guests"]) >= t.party_size,
            "enough_bedrooms": int(lst.row["bedrooms"]) >= t.bedrooms,
            "can_be_held_now": lst.status == "available",
            "under_price_ceiling": lst.nightly_cents * 100 <= t.nightly_cents * PRICE_CEILING_PCT,
        }

    def uplift_cents(self, t: Ticket, lst: Listing) -> int:
        return max(0, lst.nightly_cents - t.nightly_cents) * t.nights

    def _area_rank(self, t: Ticket, lst: Listing) -> int:
        n = lst.row["neighborhood"]
        if n == t.row["neighborhood"]:
            return 0
        if n in NEIGHBOURS.get(t.row["neighborhood"], set()):
            return 1
        return 2

    def _require_open(self, t: Ticket) -> None:
        s = self.state[t.id]
        if s.remedy == "handed_off":
            raise PolicyViolation(
                f"{t.id} was handed to a live safety agent. Only that agent decides any refund or booking."
            )
        if s.remedy is not None:
            raise PolicyViolation(f"{t.id} already has a remedy ({s.remedy}). One remedy per stay.")

    # ---------- tool bodies ----------

    def get_ticket(self, ticket_id: str) -> dict:
        t = self.ticket(ticket_id)
        s = self.state[t.id]
        return {
            **t.row,
            "nights": t.nights,
            "price_ceiling_eur": eur(self.ceiling_cents(t)),
            "qualification": self.qualification(t),
            "remedy": s.remedy,
            "remedy_detail": s.detail,
        }

    def check_listing(self, ticket_id: str, listing_id: str) -> dict:
        t, lst = self.ticket(ticket_id), self.listing(listing_id)
        tests = self.comparable_tests(t, lst)
        return {
            "ticket_id": t.id,
            "listing_id": lst.id,
            "listing": lst.row,
            "tests": tests,
            "passes": all(tests.values()),
            "price_ceiling_eur": eur(self.ceiling_cents(t)),
            "uplift_eur": eur(self.uplift_cents(t, lst)),
            "area": ["same", "neighbouring", "other"][self._area_rank(t, lst)],
        }

    def search(self, ticket_id: str, neighborhoods: list[str] | None = None, limit: int = 10) -> dict:
        t = self.ticket(ticket_id)
        self._require_open(t)
        wanted = {n.lower() for n in neighborhoods or []}
        results = []
        for lst in self.listings.values():
            tests = self.comparable_tests(t, lst)
            if not all(tests.values()):
                continue
            pref = 0 if not wanted or lst.row["neighborhood"].lower() in wanted else 1
            key = (self._area_rank(t, lst) if not wanted else pref, self.uplift_cents(t, lst), lst.id)
            results.append((key, lst))
        results.sort(key=lambda x: x[0])
        return {
            "ticket_id": t.id,
            "price_ceiling_eur": eur(self.ceiling_cents(t)),
            "comparable_count": len(results),
            "uplift_budget_remaining_eur": eur(UPLIFT_BUDGET_CENTS - self.uplift_spent_cents),
            "homes": [
                {
                    "listing_id": lst.id,
                    "title": lst.row["title"],
                    "neighborhood": lst.row["neighborhood"],
                    "area": ["same", "neighbouring", "other"][self._area_rank(t, lst)],
                    "bedrooms": int(lst.row["bedrooms"]),
                    "max_guests": int(lst.row["max_guests"]),
                    "nightly_price_eur": lst.row["nightly_price"],
                    "uplift_eur": eur(self.uplift_cents(t, lst)),
                    "rating": lst.row["rating"],
                    "instant_book": lst.row["instant_book"],
                }
                for _, lst in results[: max(1, limit)]
            ],
            "next_step": "hold_booking with one listing_id"
            if results
            else "No comparable home. Issue a full refund of total_paid (reason no_comparable_home).",
        }

    def hold(self, ticket_id: str, listing_id: str) -> dict:
        with self._lock:
            t, lst = self.ticket(ticket_id), self.listing(listing_id)
            self._require_open(t)
            tests = self.comparable_tests(t, lst)
            failed = [k for k, ok in tests.items() if not ok]
            if failed:
                raise PolicyViolation(f"{lst.id} is not a comparable home for {t.id}: fails {', '.join(failed)}.")
            uplift = self.uplift_cents(t, lst)
            if self.uplift_spent_cents + uplift > UPLIFT_BUDGET_CENTS:
                raise PolicyViolation(
                    f"Uplift EUR {eur(uplift)} would exceed the EUR 9,000 incident budget "
                    f"(EUR {eur(UPLIFT_BUDGET_CENTS - self.uplift_spent_cents)} left)."
                )
            lst.row["status"] = "on_hold"
            self.uplift_spent_cents += uplift
            detail = {
                "listing_id": lst.id,
                "check_in_date": t.row["check_in_date"],
                "check_out_date": t.row["check_out_date"],
                "nights": t.nights,
                "nightly_price_eur": lst.row["nightly_price"],
                "uplift_eur": eur(uplift),
            }
            self.state[t.id] = TicketState("rebooked", detail)
            self._audit("hold_booking", t.id, detail)
            return {"hold_id": f"HOLD-{t.id}-{lst.id}", **detail,
                    "uplift_budget_remaining_eur": eur(UPLIFT_BUDGET_CENTS - self.uplift_spent_cents)}

    def refund(self, ticket_id: str, reason: str, amount_eur: str | None = None) -> dict:
        with self._lock:
            t = self.ticket(ticket_id)
            self._require_open(t)
            if reason not in REFUND_REASONS:
                raise PolicyViolation(f"reason must be one of {REFUND_REASONS}.")
            amount = t.total_paid_cents if amount_eur in (None, "") else to_cents(amount_eur)
            if amount < 1:
                raise PolicyViolation("Refund must be at least EUR 0.01.")
            if amount > t.total_paid_cents:
                raise PolicyViolation(
                    f"EUR {eur(amount)} exceeds total_paid EUR {eur(t.total_paid_cents)}. "
                    "No refund above total_paid, including goodwill additions."
                )
            detail = {"amount_eur": eur(amount), "total_paid_eur": eur(t.total_paid_cents), "reason": reason,
                      "full_refund": amount == t.total_paid_cents}
            self.state[t.id] = TicketState("refunded", detail)
            self._audit("issue_refund", t.id, detail)
            return {"refund_id": f"RFD-{t.id}", **detail}

    def handoff(self, ticket_id: str, conditions: list[str], evidence: list[str], summary: str) -> dict:
        with self._lock:
            t = self.ticket(ticket_id)
            if self.state[t.id].remedy == "handed_off":
                raise PolicyViolation(f"{t.id} is already with a live safety agent.")
            bad = [c for c in conditions if c not in SAFETY_CONDITIONS]
            if not conditions or bad:
                raise PolicyViolation(f"conditions must be one or more of {SAFETY_CONDITIONS}; got {conditions}.")
            # Safety overrides any earlier remedy: the live agent decides from here.
            prior = self.state[t.id]
            detail = {"conditions": conditions, "evidence": evidence, "summary": summary,
                      "guest_language": t.row["guest_language"],
                      "prior_remedy": prior.remedy, "prior_detail": prior.detail}
            self.state[t.id] = TicketState("handed_off", detail)
            self._audit("handoff_to_safety_agent", t.id, detail)
            return {"handoff_id": f"TS-{t.id}", "queued_at": datetime.now(timezone.utc).isoformat(), **detail}

    def _audit(self, tool: str, ticket_id: str, detail: dict) -> None:
        if self.audit_path is None:
            return
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.audit_path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": datetime.now(timezone.utc).isoformat(), "tool": tool,
                                "ticket_id": ticket_id, **detail}) + "\n")
