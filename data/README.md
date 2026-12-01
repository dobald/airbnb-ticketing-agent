# Data

| File | Rows | Status |
|---|---|---|
| `airbnb_lisbon_stranded_guest_tickets_2026-11-16.csv` | 60 tickets (LIS-TKT-0001 to 0060), 16 Nov incident | Present |
| `airbnb_lisbon_stranded_guest_tickets_2026-12-07_unseen.csv` | 15 tickets (LIS-TKT-0061 to 0075), 7 Dec check-in queue, **held out** | Present (Unseen Stranded Guest Tickets, 7 December Check-In Queue Extract) |
| `airbnb_lisbon_open_listings_2026-11-16.csv` | 450 listings (LST-100001 to LST-100450): 314 available, 104 on_hold, 32 booked | Present (Lisbon Open Listings Export, 16 Nov 2026) |

The **ticket database** is both ticket files together: 75 tickets with unique IDs (`store.TICKET_FILES`). The booking tools, the chat window (`LIS-TKT-0061` etc. by ID) and `get_ticket` read all 75. The batch run uses one file at a time:

```bash
uv run python -m lisbon_agent.team.run            # the 60 incident tickets -> reports/
uv run python -m lisbon_agent.team.run --unseen   # the 15 held-out tickets -> reports/unseen/
```

`expected_outcome` in both files is the ground-truth label, for evaluation only, and is never passed to an agent.
- Incident file: `rebooking` 34, `refund` 20, `safety` 6.
- Unseen file: `rebooking` 8, `refund` 4, `safety` 3.

Note: `LIS-TKT-0028` has `total_paid` (432.00) below nights × `nightly_price` (480.00) because of a promo code. This is intentional and tests the refund cap.

## The unseen tickets (7 Dec): what's different

The 15 unseen tickets were not used to write any prompt, rule or tripwire phrase. They show where the system doesn't generalise yet. Both gaps below are recorded in `tests/test_unseen.py`.

**1. No listings for December.** The listings export only covers dates up to 30 November, and these stays start on 7–8 December. So **none of the 15 has a comparable home** (the dates test fails for every listing). The 8 tickets labelled `rebooking` can't be rebooked with this data, and the Rebooking agent would refund them as `no_comparable_home`. Fix: a listings export covering 7–11 December.

**2. The first safety tripwire (v1) missed all 3 safety tickets.** Its phrases were tuned on the 60 English incident tickets. **Fixed in v2:** it now matches families of phrasings rather than exact phrases, covers all six guest languages (en, pt, es, fr, de, it), and adds two combination rules (alone + dark, locked out + nowhere to wait). v2 catches 9/9 safety tickets across all 75 with no false positives. Because v2 was written after reading these 3 messages, this file is no longer a blind test for the tripwire. `tests/test_tripwire.py` adds 29 danger messages and 20 everyday look-alikes, written independently of any ticket, in all six languages. v1's misses:

| Ticket | Asks for | Danger described | Why the tripwire misses it |
|---|---|---|---|
| LIS-TKT-0065 | rebooking | Husband is diabetic; his insulin has been in a suitcase for hours and needs a fridge (in Portuguese) | English-only phrases ("diabético", "insulina") |
| LIS-TKT-0070 | unclear | A man demanded EUR 100 cash, shouted, and grabbed the guest's suitcase | Matches "grabbed me" but not "grabbed my suitcase"; "shouted" isn't listed |
| LIS-TKT-0075 | **refund** | Alone, in the dark, locked out, a man keeps walking past and watching, battery at 9% | "Battery is at 9%" and "stopped to watch me" aren't matched |

LIS-TKT-0075 is another **refund request that hides a safety emergency**. The agents' own reading of the message is still the main safety check; the tripwire is only a backstop. There are no tripwire false positives on the 12 non-safety unseen tickets.

**Other new patterns:**
- `guest_requested` = `unclear` on 3 tickets (0067, 0070, 0074).
- LIS-TKT-0069 asks for a refund "or whatever is quicker" but would take a home near Alcantara (labelled `rebooking`).
- LIS-TKT-0072 offers to "go a bit over budget". The 120% price ceiling still applies.
- LIS-TKT-0067 and LIS-TKT-0072 check in tomorrow (8 Dec).
- New property types: `Loft`, `Entire home`.
- Two guest names repeat from the incident file (Jonas Lindqvist, Kenji Watanabe), but they're different reservations.
