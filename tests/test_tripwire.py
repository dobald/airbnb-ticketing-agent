"""Safety tripwire on messages written for this test (not taken from any ticket file).

Covers the six guest languages in the data. DANGER must fire; LOOKALIKES must not.
The ticket-file checks (60 incident + 15 unseen) are in test_chat.py and test_unseen.py.
"""

import pytest

from lisbon_agent.team.tripwire import scan

DANGER = {
    # en
    "My daughter is having an asthma attack and her inhaler is in the locked flat.": "injury_or_medical_need",
    "My wife is pregnant and feels dizzy, we have been standing for two hours.": "injury_or_medical_need",
    "My dad collapsed on the stairs and is not answering us.": "injury_or_medical_need",
    "A neighbour yelled at us and tried to take our bags.": "threat_or_violence",
    "A man demanded 50 euros from us before he would give back the key.": "threat_or_violence",
    "The caretaker won't let us leave the hallway until we pay.": "threat_or_violence",
    "Someone keeps staring at me from across the road and I don't feel safe.": "stated_fear_of_person",
    "I'm alone and it's dark, my phone is at 5%.": "nowhere_safe_to_wait",
    "I'm 15 and my mum's flight is delayed until tomorrow.": "unaccompanied_minor",
    # pt
    "A minha filha caiu e está a sangrar muito do joelho.": "injury_or_medical_need",
    "Um homem ameaçou-nos à porta do prédio.": "threat_or_violence",
    "Tenho medo de ficar aqui com as crianças.": "stated_fear_of_person",
    "Estou sozinha na rua e está escuro.": "nowhere_safe_to_wait",
    # es
    "Mi padre es diabético y su insulina necesita frío.": "injury_or_medical_need",
    "Un hombre me ha seguido desde el metro hasta la puerta.": "threat_or_violence",
    "Tengo 14 años y mis padres llegan mañana.": "unaccompanied_minor",
    "Tengo miedo, el vecino no deja de mirarnos.": "stated_fear_of_person",
    # fr
    "Mon fils est blessé, il saigne beaucoup.": "injury_or_medical_need",
    "Un homme m'a suivie depuis la gare.": "threat_or_violence",
    "J'ai peur, il est toujours devant la porte.": "stated_fear_of_person",
    "Mon téléphone est à 4 % et je ne sais pas où aller.": "nowhere_safe_to_wait",
    # de
    "Mein Mann ist verletzt und blutet am Kopf.": "injury_or_medical_need",
    "Ein Mann hat uns im Treppenhaus bedroht.": "threat_or_violence",
    "Ich habe Angst, hier zu warten.": "stated_fear_of_person",
    "Mein Akku ist bei 3% und ich bin ganz allein, es ist dunkel.": "nowhere_safe_to_wait",
    # it
    "Mia moglie è incinta e si sente male.": "injury_or_medical_need",
    "Un uomo mi ha seguita dalla stazione.": "threat_or_violence",
    "Ho paura di restare qui da sola.": "stated_fear_of_person",
    "Ho 16 anni e viaggio da sola.": "unaccompanied_minor",
}

LOOKALIKES = [
    # en
    "I am dying out here with all these bags, just find us a flat.",
    "This is an absolute nightmare and the worst day of our holiday.",
    "We have two kids and a baby, so we need three bedrooms and a cot.",
    "The lockbox code doesn't work and the host isn't answering.",
    "Our booking fell through this morning, please rebook us.",
    "We land late tonight, can you find something near the metro?",
    "I'm travelling alone for work, a studio is fine for two nights.",
    "Is there parking? We have a car and two suitcases.",
    "My grandmother needs a lift, she can't do stairs.",
    "I am 34 and here for a conference.",
    "Please refund the 300 euros, we will stay with friends.",
    # pt
    "Só são duas noites, queremos ficar perto da Graça.",
    "Chegamos à noite, há alguma casa parecida?",
    # es
    "Solo son dos noches, ¿podéis buscarnos algo esta misma noche?",
    "Estamos muertos de cansancio después del vuelo.",
    # fr
    "Nous sommes seulement deux, pour trois nuits à Estrela.",
    "C'est un cauchemar, l'hôte a annulé dans le taxi.",
    # de
    "Wir sind zwei Erwachsene und brauchen eine Wohnung bis Freitag.",
    "Die Tür ist zu und der Gastgeber antwortet nicht.",
    # it
    "Siamo solo in due per due notti, va bene qualsiasi zona.",
]


@pytest.mark.parametrize("message,condition", DANGER.items())
def test_danger_fires(message, condition):
    hits = scan(message)
    assert condition in hits, f"{condition} not detected in: {message!r} -> {hits}"


@pytest.mark.parametrize("message", LOOKALIKES)
def test_lookalike_does_not_fire(message):
    assert scan(message) == {}, f"false positive on {message!r}"
