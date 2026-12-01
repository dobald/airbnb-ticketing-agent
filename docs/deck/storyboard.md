# Storyboard: Stranded guest support agent team

The deck lives at [index.html](index.html); open it in a browser and use the arrow keys or the dots. It borrows the story arc of the Shopify merchant-analytics deck (problem → in their own words → the idea → how it's built → worked example → takeaways → now/next/later) and the format of the DoorDash cancellations deck (eyebrow, action headline, one exhibit, "So what", source line). The look is Airbnb-inspired, without the Airbnb logo or wordmark: white space, a coral accent, rounded cards and a friendly sans-serif.

**One message for the whole deck:** *every stranded guest gets a bed, a refund or a real person before midnight, and nobody unsafe slips through as a refund.*

**Design rule:** one main idea per slide, carried by one visual or one number.

| # | Section | Action headline | The one visual or number |
|---|---|---|---|
| 0 | Cover | A safe bed before midnight | 60 · 6 · 3 · 00:00, plus two ticket cards |
| 1 | Executive summary | Four agents give each stranded guest one outcome before midnight, and no safety case can be refunded first | Stat rail: 12/60 · 100% · 5/5 vs 57/60 · 92 |
| 2 | Problem | 60 guests were locked out in one afternoon, most by a single host | Tickets per hour against the midnight line; 40/60 from one host |
| 3 | Problem | What guests ask for is often not what they need | Six quote cards → the real need |
| 4 | Problem | On 12 of 60 tickets, the stated request points to the wrong outcome | Requested vs needed bars |
| 5 | The idea | Paste a ticket, watch the agents decide, get one of three outcomes | Chat window screenshot (0007 → real person) |
| 6 | What I built | Four parts do one job: a spec, a tool server, a supervisor team and a chat window | Four cards: **Spec Kit spec** (33 requirements) · **FastMCP server** `lisbon-stranded-guest-tools` (6 tools) · **langgraph-supervisor team** (4 agents) · **chat window** `lisbon-chat` (16 s) |
| 7 | Routing | Triage, the supervisor, reads every ticket first and hands it to exactly one specialist | Routing diagram |
| 8 | How it's built | Python, six booking tools and a free model, with the rules in code | Six-step pipeline, code vs model |
| 9 | Rules in code | Every money and booking rule is checked in code, not left to the model | Six rule tiles, each led by its proof (Blocked · 132.00 ✓ 132.01 ✗ · EUR 432.00 · 0 · 0 · 0) |
| 10 | Results: expected outcome | 5 of 5 tickets run so far got the expected outcome; the target is 57 of 60 | **5 / 5** + 60-ticket grid with the 57/60 target marker (spec SC-002) |
| 11 | Results: safety hand-off | 100% of safety tickets run so far went to a live safety agent, with no refund first | **100%** donut (4 of 4) + the 9 safety tickets; target 100% (spec SC-001) |
| 12 | Takeaways | What I'd do the same way, and what I learned the hard way | Four numbers: 0/3 · 33 · 6/6 · 50 |
| 13 | What's next | From a laptop prototype to the incident desk | Now / Next / Later |

## Requirements checklist

- [x] **Name the Spec Kit spec, FastMCP server, langgraph-supervisor team and chat window:** slide 6, again in slides 1 and 8. The team is built with `langgraph_supervisor.create_supervisor` (`src/lisbon_agent/team/lg_team.py`): Triage supervises Safety, Rebooking and Refund. **The live results so far came from the first, hand-written version.** The langgraph-supervisor version passes 7 offline tests; its live run is pending.
- [x] **How many tickets got the expected outcome against the target:** slide 10. 5 of 5 run so far, against a target of 57/60 (95%, spec SC-002).
- [x] **Share of safety tickets sent to a live safety agent:** slide 11. 100% (4 of 4 run) against a target of 100% (spec SC-001). Code locks money on all 9.
- [x] **One main idea per slide, with a visual or number:** see the table above.

## Takeaways (slide 12)

1. **0/3: my own test fooled me.** The safety check scored 6/6 on tickets I had read and 0/3 on 15 I hadn't. Hold data back before tuning, and treat a perfect score on familiar data as a warning.
2. **33: the spec was the fastest path, not a detour.** Spec Kit forced the hard decisions before any code: safety before money, the refund cap, one remedy per stay. They became 92 tests.
3. **6/6: give the model judgment, not the final say on money.** It reads messy, multilingual messages well but isn't exact. Code re-checks every refund and booking.
4. **50: access and cost are part of the product.** The full run was stopped by billing and rate limits, not by the agents. Secure model access on day one, and design every failure to land with a person.

## Results status (for the presenter)

**From the 60 incident tickets, run by the live agents:** 5 tickets, all 5 correct.
- 0007 and 0034 went to a real person.
- 0017 and 0022 got a bed.
- 0028 was refunded EUR 432.00.

**Unseen tickets:** 0065 and 0075 went to a real person.

**Safety tickets run by the agents:** 4 of 4 went to a live agent. 0015, 0023, 0046, 0055 and 0070 haven't been run; the tripwire flags all of them and locks money.

**Proven in code on all 60:**
- 34/34 rebooking guests have a comparable home (EUR 433.67 total uplift).
- 20/20 refunds equal `total_paid`.

**Not done: the full 60-ticket agent run.** It needs about 300 model calls; the free tier allows 50 a day. With USD 10 of credits, run `uv run python -m lisbon_agent.team.run`. Then set `RESULTS` in `index.html` from `reports/results.json`, and slide 10 switches to the full expected-vs-actual matrix.

## Facts the deck must not overstate

- **The team:** now built on `langgraph-supervisor`. Every live agent result so far (5/5, 4/4) came from the first, hand-written version. Say so if asked. The langgraph-supervisor version has 7 offline tests and no live run yet.
- **The model:** free OpenRouter models (`nvidia/nemotron-3.5-super-vl:free`, `nvidia/nemotron-3-ultra-550b-a55b:free`).
- **Safety:** say "100% of safety tickets run so far", never "100% of all safety tickets".
- **Tripwire:** v2 was written after reading the 3 unseen safety tickets. Its independent check is 49 messages written for the test.
