# Storyboard: Stranded guest support agent team

The deck lives at [index.html](index.html) (open it in a browser; arrow keys or the dots move between slides). It borrows the story arc of the Shopify merchant-analytics deck (problem → in their own words → the idea → how it's built → worked example → insights → now/next/later) and the format of the DoorDash cancellations deck (eyebrow, action headline, one exhibit, "So what", source line). The look is Airbnb-inspired: white space, coral accent, rounded cards, a friendly sans-serif. It carries no Airbnb logo or wordmark.

**One message for the whole deck:** *Every stranded guest gets a bed, a refund or a real person before midnight, and nobody unsafe slips through as a refund.*

| # | Section | Action headline | Exhibit | So what |
|---|---|---|---|---|
| 0 | Cover | A safe bed before midnight | 60 guests · 6 hidden emergencies · 3 outcomes · 1 deadline | n/a |
| 1 | Executive summary | Four agents give each of 60 stranded guests one outcome, and every safety case reaches a real person | 3 numbered points + stat rail | The ask: pilot the chat window with the support leads on the next incident |
| 2 | The problem | 60 guests were locked out in one afternoon, most by a single host | Tickets opened per hour, 13:00–21:00, with the midnight deadline | Support had about 10 hours to place 177 people, by hand |
| 3 | The problem | What guests ask for is often not what they need | Six quotes → what they really need (0007, 0034, 0022, 0017, 0028, 0013) | A form-reading bot refunds an injured guest and closes the ticket |
| 4 | The problem | On 12 of 60 tickets the stated request points to the wrong outcome | Requested vs needed, stacked bars | Read the whole message; never route on the form field |
| 5 | The idea | Paste a ticket, watch the agents decide, get one of three outcomes | Chat window screenshot: LIS-TKT-0007 handed to a real person | The support lead sees the reasoning, not just the answer |
| 6 | How tickets reach the right agent | Triage reads every ticket first and hands it to exactly one specialist | Routing diagram: Triage → Safety / Rebooking / Refund, with allowed hand-offs | Safety is checked first, and again on every new message |
| 7 | How it's built | Python, six booking tools and a free model, with the rules in code | Build pipeline (6 steps) + stack chips | The model picks a route; code checks every rule before money moves |
| 8 | How it's built | Every money and booking rule is checked in code, not left to the model | Rules → where they're enforced table | The policy can't be talked out of its limits |
| 9 | Results | Every ticket run so far got the right outcome; the full 60-ticket agent run waits on model credits | Three cards: proven in code on all 60 / proven with live agents (7 of 7) / pending | Rules proven on all 60; agents proven on the hardest tickets; a full run only needs credits |
| 10 | Results | Every safety case run so far reached a real person, and code blocks money on all nine | 9 safety tickets × (agents, tripwire, money before hand-off) | Two independent safety checks; zero money can move first |
| 11 | Key insights | What building it taught me | 5 numbered insights | n/a |
| 12 | What's next | From a prototype to the incident desk | Now / Next / Later | n/a |

## Key insights to highlight

1. **The request is not the need.** On 12 of 60 tickets, `guest_requested` points to the wrong outcome. Six of those are safety emergencies phrased as a refund, a room, a callback or a question. The agents read the whole message.
2. **Safety before money, enforced in code.** The model decides the route, but code refuses any refund or booking on a flagged ticket until a live safety agent has it. Even a model that slips can't refund LIS-TKT-0007 (tested).
3. **Test on tickets you haven't seen.** The first safety tripwire caught 6/6 on the 60 tickets it was tuned on, and 0/3 on the 15 unseen 7 Dec tickets. The fix (phrase families, six languages) catches 9/9. The agents themselves caught the unseen ones too.
4. **Outcomes come from the tools, not the model's words.** The report reads each outcome back from the booking tools. A claim like "I booked it" counts for nothing unless a hold exists.
5. **Data limits are product limits.**
   - The 120% price ceiling, not the EUR 9,000 budget, is the binding money limit: at most EUR 6,327 of uplift for the 34 rebookings.
   - Placing all 34 in queue order used only EUR 433.67.
   - December has no listings, so 0 of the 15 unseen guests can be rebooked.
6. **Free models need a fallback.**
   - One hung for 17 minutes; another answered in 16 seconds.
   - The free tier stops at 50 calls a day, which blocked the full 60-ticket run.
   - Every failure goes to a human queue, never a guess.

## Results status (for the presenter)

- **Proven in code on all 60 tickets:**
  - 34/34 rebooking guests have a comparable home; all placed for EUR 433.67 uplift.
  - 20/20 refunds equal `total_paid`.
  - The tripwire flags 6/6 safety tickets with 0 false positives (9/9 with the unseen set).
  - 85 tests pass.
- **Proven with live agents (free models), 7 of 7 correct:**
  - 0007, 0034, 0065 and 0075 went to a real person.
  - 0017 and 0022 got a bed; 0028 was refunded EUR 432.00.
- **Not yet done: the full 60-ticket agent run.**
  - Two attempts were stopped by OpenRouter limits: no credits on the paid model, then the free daily cap of 50 calls. About 300 calls are needed.
  - With USD 10 of credits, run `uv run python -m lisbon_agent.team.run`.
  - Then set `RESULTS` in `index.html` from `reports/results.json`, and slide 9 switches to the expected-vs-actual matrix.

## Facts the deck must not overstate

- **Orchestration:** hand-written Python, not LangGraph.
- **Model:** a free OpenRouter model (`nvidia/nemotron-3.5-super-vl:free`). The paid run failed on credits.
- **Safety:** agents have handled 4 of the 9 safety tickets live (0007, 0034, 0065, 0075), all to a real person. The other 5 are flagged by the tripwire, which blocks money, but haven't had a live agent run yet.
- **Tripwire:** v2 was written after reading the 3 unseen safety tickets. Its independent check is 49 messages written for the test.
