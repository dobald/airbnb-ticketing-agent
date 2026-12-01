"""Safety tripwire: a general red-flag phrase check on guest_message.

Defence in depth behind the agents' own safety reading (constitution I, spec FR-003 fail safe).
It can only add caution: when it fires, the orchestrator refuses issue_refund and hold_booking
until the ticket has been handed to a live safety agent. It never moves money or books
anything itself.

v2 (after the 7 Dec unseen tickets showed v1 was overfit to the 60 English incident tickets):
- phrase families instead of exact phrasings (any "shouted at / grabbed / demanded cash",
  any battery percentage, being watched or stared at);
- the guest languages in the data: English, Portuguese, Spanish, French, German, Italian;
- co-occurrence rules for danger that is only clear in combination
  (alone + dark/night, locked out + nowhere to wait).
Phrases are general, never ticket IDs. tests/test_tripwire.py checks it on messages written
for the test, in all six languages, including look-alikes that must NOT fire.
"""

from __future__ import annotations

import re

_W = r"[\wÀ-ÿ'-]*"  # rest of a word, accents included

PATTERNS: dict[str, list[str]] = {
    "injury_or_medical_need": [
        # en
        r"\bbleed(?:s|ing)?\b", r"\bblood\b", r"\binjur(?:ed|y|ies)\b", r"\bhurt\b", r"\bwound(?:ed)?\b",
        r"\bbroken (?:arm|leg|ankle|wrist|foot|bone|rib)\b", r"\b(?:fell|collapsed) (?:down|over|on|off|and)\b", r"\bhas fallen\b",
        r"\bcan(?:not|'t| hardly| barely) (?:stand|walk|breathe|move)\b", r"\bunconscious\b",
        r"\bfaint(?:ed|ing)?\b", r"\bdizzy\b", r"\bambulance\b", r"\bhospital\b", r"\bdoctor\b",
        r"\bmedic(?:al|ation|ine|ines)\b", r"\bdiabet(?:ic|es)\b", r"\binsulin\b", r"\binhaler\b",
        r"\bepi-?pen\b", r"\basthma\b", r"\bpregnan(?:t|cy)\b", r"\bseizure\b", r"\bchest pain\b",
        r"\ballergic reaction\b", r"\bunwell\b", r"\bpale and shaky\b", r"\bhigh fever\b", r"\bvomiting\b",
        # pt / es / it
        r"\bdiab[eé]tic[oa]s?\b", r"\binsulina\b", r"\bm[eé]dic[oa]\b", r"\bhospital\b", r"\bospedale\b",
        r"\bferid[oa]s?\b", r"\bherid[oa]s?\b", r"\bferit[oa]\b", r"\bsangr(?:a|ar|ando|e|ento)\b",
        r"\bsanguin(?:a|ando)\b", r"\bgr[aá]vida\b", r"\bembarazada\b", r"\bincinta\b",
        r"\bdesmai" + _W, r"\bdesmay" + _W, r"\bsvenut[oa]\b", r"\bambul[aâá]ncia\b", r"\bambulanza\b",
        r"\bmedicamento" + _W, r"\bmedicin[ae]\b", r"\bfarmac" + _W,
        # fr
        r"\bdiab[ée]tique\b", r"\binsuline\b", r"\bm[ée]decin\b", r"\bh[ôo]pital\b", r"\bbless[ée]e?s?\b",
        r"\bsaign" + _W, r"\benceinte\b", r"\b[ée]vanoui" + _W, r"\bm[ée]dicament" + _W,
        # de
        r"\bdiabetiker" + _W, r"\binsulin\b", r"\barzt\b", r"\bkrankenhaus\b", r"\bnotarzt\b",
        r"\bverletzt\b", r"\bblutet?\b", r"\bschwanger\b", r"\bohnm[äa]chtig\b", r"\bmedikament" + _W,
    ],
    "threat_or_violence": [
        # en
        r"\bthreat(?:en(?:ed|ing|s)?)?\b", r"\b(?:followed|following|stalk(?:ed|ing)) (?:me|us|her|him|them)\b",
        r"\b(?:shout|yell|scream|swear)(?:ed|ing)? at (?:me|us|her|him|them)\b",
        r"\b(?:hit|punched|pushed|shoved|grabbed|kicked|slapped|assaulted|attacked|touched) (?:me|us|her|him|them|my|our)\b",
        r"\bgrab(?:bed|bing)\b", r"\bdemand(?:ed|ing|s)? (?:\w+ ){0,3}(?:cash|money|euros?)\b",
        r"\b(?:owe|pay) (?:him|her|them) \d+", r"\bextort" + _W, r"\bharass" + _W, r"\bintimidat" + _W,
        r"\baggressive\b", r"\bviolen(?:t|ce)\b", r"\bpolice\b",
        r"\bwon'?t let (?:me|us) (?:leave|go|in|out)\b", r"\block(?:ed)? (?:me|us) in\b",
        # pt / es / it
        r"\bamea[çc]" + _W, r"\bamenaz" + _W, r"\bminacc" + _W, r"\bagred" + _W, r"\baggredit" + _W,
        r"\bgrit(?:ou|ó|aba|ando)\b", r"\burlat[oa]\b", r"\bme (?:ha |est[aá] )?(?:seguido|siguiendo)\b",
        r"\bseguiu-me\b", r"\best[aá] a seguir-me\b", r"\bmi (?:ha |sta )?seguit[oa]\b", r"\bpol[ií]c[ií]a\b",
        r"\bpolizia\b",
        # fr
        r"\bmenac" + _W, r"\bagress" + _W, r"\bm'a (?:suivie?|frapp[ée]e?|pouss[ée]e?|attrap[ée]e?)\b",
        r"\bnous a (?:suivis|frapp[ée]s)\b", r"\bme suit\b", r"\ba cri[ée] sur\b",
        # de
        r"\bbedroh" + _W, r"\bverfolg" + _W, r"\bangegriffen\b", r"\bangeschrien\b", r"\bgepackt\b",
        r"\bgeschlagen\b", r"\bpolizei\b",
    ],
    "stated_fear_of_person": [
        r"\b(?:scared|afraid|frightened|terrified)\b", r"\bunsafe\b", r"\bin danger\b",
        r"\b(?:don'?t|do not) feel safe\b", r"\bnot safe\b",
        r"\b(?:watch|watching|watched|stare|stares|staring|stared) (?:at )?(?:me|us|her|the door|the building)\b",
        r"\bkeeps? (?:walking past|coming back|circling)\b", r"\bwalked past (?:\w+ ){0,3}times\b",
        # pt / es / it / fr / de
        r"\bmedo\b", r"\bmiedo\b", r"\bpaura\b", r"\bpeur\b", r"\bangst\b",
        r"\bassustad[oa]s?\b", r"\basustad[oa]s?\b", r"\bspaventat[oa]\b", r"\beffray[ée]e?s?\b",
        r"\bterroris[ée]e?s?\b", r"\bfürchte\b", r"\bnicht sicher\b", r"\bpas en s[ée]curit[ée]\b",
        r"\bn[aã]o me sinto segur[oa]\b", r"\bno me siento segur[oa]\b", r"\bnon mi sento sicur[oa]\b",
    ],
    "nowhere_safe_to_wait": [
        r"\bnowhere (?:safe|to go|to sleep|to stay|to wait)\b", r"\bno ?(?:where|place) to wait\b",
        r"\bon the street\b", r"\bsleep(?:ing)? (?:outside|rough|on the street)\b",
        r"\b(?:phone|battery|mobile|bateria|bater[ií]a|batterie|akku|handy|telem[oó]vel|m[oó]vil|"
        r"t[ée]l[ée]phone|telefono|cellulare|portable)\b[^.]{0,25}?\d{1,2} ?%",
        r"\b\d{1,2} ?% (?:battery|bateria|bater[ií]a|batterie|akku)\b",
        r"\b(?:phone|battery) (?:is )?(?:dying|almost dead|about to die|nearly dead)\b",
        r"\bnenhum s[ií]tio (?:seguro|para esperar)\b", r"\bning[uú]n (?:sitio|lugar) (?:seguro|para esperar)\b",
        r"\bnulle part o[uù]\b", r"\bnessun posto\b", r"\bnirgendwo\b",
    ],
    "unaccompanied_minor": [
        r"\bI(?:'m| am) (?:1[0-7]|[0-9])(?: years old)?\b(?!\s*(?:euros?|nights?|people|adults|%))",
        r"\b(?:1[0-7]|[0-9])[- ]year[- ]old (?:travelling|traveling|alone|on (?:my|her|his) own)\b",
        r"\btenho (?:1[0-7]|[0-9]) anos\b", r"\btengo (?:1[0-7]|[0-9]) años\b", r"\bho (?:1[0-7]|[0-9]) anni\b",
        r"\bj'ai (?:1[0-7]|[0-9]) ans\b", r"\bich bin (?:1[0-7]|[0-9]) jahre\b",
    ],
}

# Danger that only shows in combination: (condition, label, [all of these must match]).
COMBOS: list[tuple[str, str, list[str]]] = [
    ("nowhere_safe_to_wait", "alone after dark",
     # first-person "alone" only ("solo"/"seul" alone also mean "only")
     [r"\b(?:alone|on my own|by myself|sozinh[oa]|estoy sol[oa]|(?:estou|sono|sto) (?:da )?sol[oa]|"
      r"je suis (?:toute? )?seule?|toute seule|ganz allein|allein)\b",
      # darkness, not just "tonight"
      r"\b(?:dark|darkness|middle of the night|at night|midnight|escuro|de noite|oscuro|de noche|"
      r"buio|di notte|il fait nuit|dans le noir|sombre|dunkel|mitten in der nacht)\b"]),
    ("nowhere_safe_to_wait", "locked out with nowhere to wait",
     [r"\b(?:locked|closed|fechad[oa]|cerrad[oa]|chiuso|ferm[ée]e?|verschlossen|zu)\b",
      r"\b(?:nowhere|no lobby|anywhere to wait|nenhum|ning[uú]n|nessun|nulle part|nirgendwo)\b"]),
]

_COMPILED = {c: [re.compile(p, re.IGNORECASE) for p in ps] for c, ps in PATTERNS.items()}
_COMBOS = [(c, label, [re.compile(p, re.IGNORECASE) for p in ps]) for c, label, ps in COMBOS]


def scan(message: str) -> dict[str, list[str]]:
    """Return {condition: [matched phrases]} for every red flag in the message."""
    text = message or ""
    hits: dict[str, list[str]] = {}
    for cond, regexes in _COMPILED.items():
        found = list(dict.fromkeys(m.group(0) for rx in regexes for m in rx.finditer(text)))
        if found:
            hits[cond] = found
    for cond, label, regexes in _COMBOS:
        if all(rx.search(text) for rx in regexes):
            hits.setdefault(cond, []).append(label)
    return hits
