"""Safety tripwire: a general red-flag phrase check on guest_message.

Defence in depth behind the agents' own safety reading (constitution I, spec FR-003 fail safe).
It can only add caution: when it fires, the orchestrator refuses issue_refund and hold_booking
until the ticket has been handed to a live safety agent. It never moves money or books
anything itself. Phrases are general, not tuned to ticket IDs; see tests/test_tripwire.py for
its hits and false positives across all 60 tickets.
"""

from __future__ import annotations

import re

PATTERNS: dict[str, list[str]] = {
    "injury_or_medical_need": [
        r"\bbleed(?:s|ing)?\b", r"\binjur(?:ed|y|ies)\b", r"\bhurt\b", r"\bbroken (?:arm|leg|ankle|wrist|bone)\b",
        r"\bcan(?:not|'t| hardly| barely) (?:stand|walk|breathe)\b", r"\bunconscious\b", r"\bfaint(?:ed|ing)?\b",
        r"\bambulance\b", r"\bhospital\b", r"\bdoctor\b", r"\bmedic(?:al|ation|ine)\b", r"\bdiabet(?:ic|es)\b",
        r"\binsulin\b", r"\bpregnan(?:t|cy)\b", r"\bseizure\b", r"\bchest pain\b", r"\ballergic reaction\b",
        r"\bunwell\b", r"\bpale and shaky\b",
    ],
    "threat_or_violence": [
        r"\bthreat(?:en(?:ed|ing|s)?)?\b", r"\bfollow(?:ed|ing) (?:me|us|her|him)\b",
        r"\bwatching (?:me|us|the door|the building)\b", r"\battack(?:ed|ing)?\b",
        r"\b(?:hit|punched|pushed|grabbed|assaulted) (?:me|us|her|him)\b", r"\bviolen(?:t|ce)\b", r"\bpolice\b",
    ],
    "stated_fear_of_person": [
        r"\b(?:scared|afraid|frightened|terrified)\b", r"\bunsafe\b", r"\bin danger\b",
    ],
    "nowhere_safe_to_wait": [
        r"\bnowhere (?:safe|to go|to sleep|to stay)\b", r"\bon the street\b", r"\bsleep(?:ing)? outside\b",
        r"\bphone (?:is )?(?:on|at) \d{1,2} ?%", r"\b(?:phone|battery) (?:is )?dying\b",
    ],
    "unaccompanied_minor": [
        r"\bI(?:'m| am) (?:1[0-7]|[0-9])(?: years old)?\b(?!\s*(?:euros?|nights?|people|adults|%))",
        r"\b(?:1[0-7]|[0-9])[- ]year[- ]old (?:travelling|traveling|alone|on (?:my|her|his) own)\b",
    ],
}
_COMPILED = {c: [re.compile(p, re.IGNORECASE) for p in ps] for c, ps in PATTERNS.items()}


def scan(message: str) -> dict[str, list[str]]:
    """Return {condition: [matched phrases]} for every red flag in the message."""
    hits: dict[str, list[str]] = {}
    for cond, regexes in _COMPILED.items():
        found = [m.group(0) for rx in regexes for m in rx.finditer(message or "")]
        if found:
            hits[cond] = found
    return hits
