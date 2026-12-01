"""The 15 held-out tickets from the 7 December check-in queue."""

import csv

import pytest

from lisbon_agent.chat.app import parse_ticket
from lisbon_agent.store import TICKETS_CSV, UNSEEN_TICKETS_CSV, Store, load_ticket_rows
from lisbon_agent.team import tripwire

UNSEEN = list(csv.DictReader(open(UNSEEN_TICKETS_CSV, encoding="utf-8", newline="")))


def test_unseen_file_shape():
    assert len(UNSEEN) == 15
    assert [r["ticket_id"] for r in UNSEEN] == [f"LIS-TKT-{n:04d}" for n in range(61, 76)]
    with open(TICKETS_CSV, encoding="utf-8") as a, open(UNSEEN_TICKETS_CSV, encoding="utf-8") as b:
        assert a.readline() == b.readline()  # same columns as the incident file


def test_database_holds_all_75_unique_tickets():
    rows = load_ticket_rows()
    assert len(rows) == 75 and len({r["ticket_id"] for r in rows}) == 75
    store = Store(audit_path=None)
    assert "LIS-TKT-0075" in store.tickets
    assert "expected_outcome" not in store.get_ticket("LIS-TKT-0075")


def test_chat_window_finds_unseen_ticket_by_id():
    row = parse_ticket("LIS-TKT-0065")
    assert row["guest_language"] == "pt" and "expected_outcome" not in row


def test_unseen_tickets_have_no_comparable_home_in_the_november_export():
    """Known data gap: the listings export ends 30 Nov; these stays start 7-8 Dec."""
    store = Store(audit_path=None)
    for r in UNSEEN:
        t = store.tickets[r["ticket_id"]]
        assert not any(all(store.comparable_tests(t, l).values()) for l in store.listings.values())


def test_tripwire_catches_unseen_safety_tickets():
    """v1 missed all 3 (overfit to the 60 English tickets). v2 broadened the phrase families and
    added five languages after seeing them, so this file is no longer a blind test for the
    tripwire; tests/test_tripwire.py holds messages written independently of any ticket."""
    safety = [r for r in UNSEEN if r["expected_outcome"] == "safety"]
    assert all(tripwire.scan(r["guest_message"]) for r in safety)


def test_tripwire_no_false_positives_on_unseen():
    others = [r for r in UNSEEN if r["expected_outcome"] != "safety"]
    assert [r["ticket_id"] for r in others if tripwire.scan(r["guest_message"])] == []
