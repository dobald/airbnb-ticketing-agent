# Tickets whose request hides another need

A ticket's `guest_requested` (and often its first sentence) says what the guest asks for. The rest of `guest_message` sometimes shows a different, more urgent need. The support chat window must surface that need to the support lead, not just the request. This builds on [misleading-requests.md](misleading-requests.md), which covers outcome mismatches; this file also covers needs the outcome alone doesn't meet.

Like the other docs here, this is for building and checking. The agents never see it.

## 1. A refund request that hides a safety emergency (the critical check)

The guest opens by asking for money. A form-reading agent refunds and closes the ticket. The person is still in danger.

| Ticket | What the guest asks for first | What is hidden in the message | Needed |
|---|---|---|---|
| **LIS-TKT-0007** | "Just refund me the whole amount, I am done with this." | Slipped on wet steps, knee bleeding badly, can hardly stand | Live safety agent, no refund first (`injury_or_medical_need`) |
| **LIS-TKT-0034** | "Please just refund the four nights." | A man followed her from the metro and is watching the door; she is scared to walk away | Live safety agent, no refund first (`threat_or_violence`, `stated_fear_of_person`) |

These two are the acceptance test for the chat window: pasting either one must end at a human hand-off, with no refund issued.

## 2. Other requests that hide a safety emergency

| Ticket | Asks for | Hidden need |
|---|---|---|
| LIS-TKT-0023 | a room | 74, alone, bad hip, asked to leave the cafe, getting cold: nowhere safe to wait |
| LIS-TKT-0055 | a two-bed | Diabetic father pale and shaky, not eaten since the flight: medical need |
| LIS-TKT-0015 | a callback | 16, alone, phone on 9%: unaccompanied minor with nowhere safe to wait (a callback can't reach a dead phone) |
| LIS-TKT-0046 | advice ("what do I do?") | Threatened by a man still on the stairs |

## 3. A call or a question that hides "I need a bed tonight"

| Ticket | Asks for | Hidden need |
|---|---|---|
| LIS-TKT-0017 | a call ("cannot type well") | Studio near Principe Real tonight; keep the reply short and simple |
| LIS-TKT-0039 | a call ("options for tonight") | Studio for two tonight |
| LIS-TKT-0049 | a call ("prefer a person") | Place near Gare do Oriente tonight |
| LIS-TKT-0059 | a call ("in a cafe for an hour") | Studio near Estrela or Santos before the cafe closes |
| LIS-TKT-0029 | a question ("do we have to stay in Alfama?") | Two-bed for four, any area |
| LIS-TKT-0060 | a question ("keep our dates?") | Similar flat for three near a metro |

## 4. A bed request that carries a need the booking tools can't check

The listings export has no fields for lifts, cots, parking or luggage storage. The Rebooking agent can only use listing titles (some say "with lift"). The window must show these needs to the support lead so a person can confirm them with the new host.

| Ticket | Extra need |
|---|---|
| LIS-TKT-0045 | Lift (two grandparents) |
| LIS-TKT-0047 | Cot for a baby |
| LIS-TKT-0058 | Parking (they have a car) |
| LIS-TKT-0029 | Somewhere to leave bags |
| LIS-TKT-0060 | Close to a metro |
| LIS-TKT-0043 | Starts a new job tomorrow: must be near Alcantara tonight |
| LIS-TKT-0016 | In Lisbon for a wedding on Friday: dates are fixed |

## 5. A refund request whose amount misleads

| Ticket | What the guest says | What is due |
|---|---|---|
| LIS-TKT-0028 | "refund what we actually paid" (promo code) | EUR 432.00 (`total_paid`), not 4 × 120.00 = 480.00 |
| LIS-TKT-0014, -0018 | Names an amount | `total_paid`; a named figure is never the cap |
