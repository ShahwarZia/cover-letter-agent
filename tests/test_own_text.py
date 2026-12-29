"""What I may type into a letter, and what the check says about it."""

import random
import time
from collections.abc import Sequence
from datetime import date

import pytest
from person import BEFORE, CLINIC, INPUTS, INTRO, JOB, LETTER, NOW

from cover_letter_agent.claims.check import Claim, check_paragraphs
from cover_letter_agent.inputs.load import Inputs
from cover_letter_agent.inputs.me import Me, Place
from cover_letter_agent.writer.types import Paragraph

TEXTS = [paragraph.text for paragraph in LETTER]
# The two halves of BEFORE.
COMPANY, PROJECT = BEFORE.text.split(" In einem eigenen Projekt")
PROJECT = "In einem eigenen Projekt" + PROJECT


def _check(
    texts: Sequence[str],
    written: Sequence[Paragraph] = LETTER,
    inputs: Inputs = INPUTS,
) -> tuple[list[str], list[Claim]]:
    """The facts of the paragraphs that are not as written, and the claims."""
    paragraphs, claims, typed = check_paragraphs(
        texts, written, inputs, date(2026, 12, 27)
    )
    assert [paragraph.text for paragraph in paragraphs] == list(texts)
    assert all(claim.words in texts[claim.paragraph - 1] for claim in claims)
    unchanged = [paragraph.text for paragraph in written]
    # Without the typed facts, which tests/test_typed.py is about.
    facts = [
        " ".join(i for i in p.facts if i not in typed)
        for p in paragraphs
        if p.text not in unchanged
    ]
    return facts, claims


def _changed(number: int, old: str, new: str) -> list[str]:
    texts = list(TEXTS)
    assert old in texts[number - 1]
    texts[number - 1] = texts[number - 1].replace(old, new)
    return texts


@pytest.mark.parametrize(
    ("number", "old", "new", "facts"),
    [
        (2, "Außerdem", "Zusätzlich", "F1 F3 F4"),
        (2, "Von 2020 bis 2024", "Seit 2022 in Vollzeit und davor", "F1 F3 F4"),
        # A technology of the same company brings its fact with it.
        (2, "eingeführt.", "eingeführt und alles mit Docker gebaut.", "F1 F3 F4 F6"),
        # What I delete takes its fact with it.
        (3, " " + PROJECT, "", "F7 F8"),
        (3, COMPANY + " ", "", "F9"),
    ],
)
def test_a_true_change(number: int, old: str, new: str, facts: str) -> None:
    found, claims = _check(_changed(number, old, new))
    assert claims == []
    if old == "Von 2020 bis 2024":
        assert found[0].startswith(facts)
    else:
        assert found == [facts]


@pytest.mark.parametrize(
    ("number", "old", "new", "reason"),
    [
        (2, "Von 2020", "Von 2011", '"2011" is in none of your facts'),
        (2, "Von 2020", "Von 2014", '"2014" is only in F13 (education)'),
        (
            2,
            "eingeführt.",
            "eingeführt und mit Kubernetes gearbeitet.",
            '"Kubernetes" is in none of your facts',
        ),
        (2, "Vue 3 und", "Vue 3, MySQL und", '"MySQL" is only in F8 (Beispiel Daten)'),
        (
            3,
            "In einem eigenen Projekt",
            "In einem Projekt",
            "it uses an own project (F9), but doesn't say so",
        ),
        (3, "drei Jahre", "fünf Jahre", '"fünf Jahre" is in none of your facts'),
    ],
)
def test_a_false_change(number: int, old: str, new: str, reason: str) -> None:
    _, claims = _check(_changed(number, old, new))
    assert [(claim.paragraph, claim.reason) for claim in claims] == [(number, reason)]


@pytest.mark.parametrize(
    ("text", "facts"),
    [
        (
            "Bei Beispiel Daten habe ich auch jede Nacht Daten von 12 Kunden geladen.",
            "F8",
        ),
        (
            "Bei Muster Praxissoftware habe ich mit Vue 3 gearbeitet, bei Beispiel "
            "Daten vorher mit Python.",
            "F8 F2",
        ),
        ("2014 habe ich meinen Bachelor in Medieninformatik abgeschlossen.", "F13"),
        ("In einem weiteren eigenen Projekt habe ich mit FastAPI gearbeitet.", "F10"),
        ("Ich gebe meine Masterarbeit im Mai 2027 ab.", "F12"),
        ("Ich gebe meine Masterarbeit am 31.05.2027 ab.", "F12"),
        # F1 names 2024 too, but not this month.
        ("Mein Studium geht noch bis Mai 2027, seit Mai 2022 arbeite ich.", "F1 F12"),
        ("Insgesamt bringe ich über sieben Jahre Erfahrung mit.", "F1 F7"),
        # No name and no number: nothing to show, and no problem.
        ("Ich arbeite gern im Team und erkläre Dinge verständlich.", ""),
        ("Vielen Dank für Ihre Zeit. Ich freue mich auf Ihre Antwort.", ""),
    ],
)
def test_a_new_paragraph_that_is_true(text: str, facts: str) -> None:
    assert _check([*TEXTS, text]) == ([facts], [])


@pytest.mark.parametrize(
    ("text", "facts", "words", "reason"),
    [
        (
            "Ich habe auch mit FastAPI gearbeitet.",
            "",
            "FastAPI",
            '"FastAPI" is only in F10 (own projects)',
        ),
        (
            "Meine Gehaltsvorstellung liegt bei 52.000 Euro im Jahr.",
            "",
            "52.000",
            '"52.000" is in none of your facts',
        ),
        (
            "Insgesamt bringe ich zehn Jahre Erfahrung als Entwicklerin mit.",
            "",
            "zehn Jahre",
            '"zehn Jahre" is in none of your facts',
        ),
        # F12 says "Mai 2027". So I see the right month next to my sentence.
        (
            "Ich kann ab dem 1. Juni 2027 bei Ihnen anfangen.",
            "F12",
            "Juni 2027",
            '"Juni 2027" is in none of your facts',
        ),
        (
            "Ich kann ab dem 01.06.2027 bei Ihnen anfangen.",
            "F12",
            "06.2027",
            '"06.2027" is in none of your facts',
        ),
        # Without the year, one hint is enough.
        (
            "Ich kann ab 03/2028 bei Ihnen anfangen.",
            "",
            "2028",
            '"2028" is in none of your facts',
        ),
    ],
)
def test_a_new_paragraph_that_no_fact_shows(
    text: str, facts: str, words: str, reason: str
) -> None:
    found, claims = _check([*TEXTS, text])
    assert found == [facts]
    assert claims == [Claim(paragraph=5, words=words, reason=reason, typed=True)]


@pytest.mark.parametrize(
    ("texts", "facts"),
    [
        ([INTRO.text, JOB.text, COMPANY, PROJECT, NOW.text], ["F7 F8", "F9"]),
        ([INTRO.text, f"{JOB.text} {BEFORE.text}", NOW.text], ["F1 F3 F4 F7 F8 F9"]),
        ([INTRO.text, NOW.text, JOB.text, BEFORE.text], []),
    ],
    ids=["split", "joined", "moved"],
)
def test_the_words_say_which_paragraph_it_was(
    texts: list[str], facts: list[str]
) -> None:
    assert _check(texts) == (facts, [])


def test_a_sentence_moved_to_the_wrong_company() -> None:
    job = f"{JOB.text} Dort habe ich auch Programme mit MySQL gebaut."
    _, claims = _check([INTRO.text, job, PROJECT, NOW.text])
    assert [claim.reason for claim in claims] == [
        '"MySQL" is only in F8 (Beispiel Daten)'
    ]


# The writer itself has put two jobs together, without naming one.
UNNAMED = Paragraph(
    facts=("F1", "F3"),
    text="In meiner letzten Stelle habe ich mit Vue 3 einen Kalender gebaut.",
)
MIXED = UNNAMED.model_copy(
    update={"text": f"{UNNAMED.text} Dort habe ich auch Programme mit MySQL gebaut."}
)


@pytest.mark.parametrize(
    "text",
    [MIXED.text, MIXED.text.replace("einen", "den")],
    ids=["unchanged", "one-word-corrected"],
)
def test_what_the_writer_got_wrong_stays_wrong(text: str) -> None:
    _, claims = _check([INTRO.text, text], written=(INTRO, MIXED))
    assert [claim.reason for claim in claims] == ["MySQL is not in F1, F3"]


def test_the_search_never_mixes_in_a_second_company() -> None:
    text = f"{UNNAMED.text} Ich habe auch mit MySQL gearbeitet."
    facts, claims = _check([INTRO.text, text], written=(INTRO, UNNAMED))
    assert facts == ["F1 F3"]
    assert [claim.reason for claim in claims] == [
        '"MySQL" is only in F8 (Beispiel Daten)'
    ]


def test_if_my_text_names_the_other_company_it_has_to_name_both() -> None:
    text = f"{UNNAMED.text} Bei Beispiel Daten habe ich vorher mit MySQL gearbeitet."
    facts, claims = _check([INTRO.text, text], written=(INTRO, UNNAMED))
    # F7 for the company, and F8 because it names MySQL.
    assert facts == ["F1 F3 F7 F8"]
    assert {claim.reason for claim in claims} == {
        "it uses F1 from Muster Praxissoftware, but names only Beispiel Daten",
        "it uses F3 from Muster Praxissoftware, but names only Beispiel Daten",
    }


@pytest.mark.parametrize(
    ("text", "facts"),
    [
        ("Bei Beispiel Daten habe ich vorher mit MySQL gearbeitet.", "F7 F8"),
        ("Bei Beispiel Daten habe ich von 2015 bis 2018 gearbeitet.", "F7"),
    ],
)
def test_a_company_and_a_technology_bring_the_fact_that_names_it(
    text: str, facts: str
) -> None:
    """Any fact of the company is enough for the check. But I want to read the right
    one next to my sentence."""
    assert _check([*TEXTS, text]) == ([facts], [])


def test_a_fact_of_the_paragraph_that_names_the_technology_is_enough() -> None:
    """F3 has Vue, so F2 of the same company is not added for it."""
    text = JOB.text.replace("Dort habe", "Bei Muster Praxissoftware habe")
    assert _check([INTRO.text, text]) == (["F1 F3 F4"], [])


TEAM = Paragraph(
    facts=("F1", "F2"),
    text="Bei Muster Praxissoftware habe ich eine Webanwendung mitentwickelt, mit "
    "der Arztpraxen ihre Termine planen.",
)


@pytest.mark.parametrize("new", ["entwickelt", "mit Docker entwickelt"])
def test_a_found_fact_does_not_hide_that_i_did_only_a_part(new: str) -> None:
    text = TEAM.text.replace("mitentwickelt", new)
    _, claims = _check([INTRO.text, text], written=(INTRO, TEAM))
    assert [claim.reason for claim in claims] == [
        'it says "entwickelt", but the fact says "mitentwickelt" (F2)'
    ]


def test_a_new_fact_counts_at_the_next_check() -> None:
    texts = [
        INTRO.text,
        JOB.text.replace("eingeführt.", "eingeführt und Redis benutzt."),
    ]
    _, claims = _check(texts)
    assert [claim.reason for claim in claims] == ['"Redis" is in none of your facts']

    facts = INPUTS.me.facts | {"F16": "Ich habe auch mit Redis gearbeitet."}
    places = INPUTS.me.places | {"F16": CLINIC}
    me = INPUTS.me.model_copy(update={"facts": facts, "places": places})
    inputs = INPUTS.model_copy(update={"me": me})
    assert _check(texts, inputs=inputs) == (["F1 F3 F4 F16"], [])


def test_random_changes_never_break_the_check() -> None:
    """``_check`` asserts that each claim names words that stand in its paragraph."""
    chance = random.Random(3)
    words = " ".join(TEXTS).split()
    words += "Kubernetes 2011 MySQL Beispiel Daten 12 vier Jahre eigenen".split()
    for _ in range(100):
        texts = list(TEXTS)
        some = texts[chance.randrange(4)].split()
        for _ in range(chance.randrange(1, 12)):
            at = chance.randrange(len(some))
            some[at : at + chance.randrange(4)] = chance.choices(
                words, k=chance.randrange(3)
            )
            some = some or ["Ich"]
        texts[chance.randrange(4)] = " ".join(some)
        chance.shuffle(texts)
        _check(texts)


def test_60_facts_of_the_longest_size() -> None:
    """The search compares each sentence with many groups of facts. Without the caches
    in ``claims/``, this takes 15 times as long, and the API can do nothing else then.
    """
    names = "Vue 3, TypeScript, Nuxt, Python, Docker, MySQL, Redis, Kafka".split(", ")
    facts = {}
    for i in range(1, 61):
        some = ", ".join(names[(i + step) % 8] for step in (0, 2, 5))
        text = f"Von {2000 + i % 25} bis {2001 + i % 25} habe ich mit {some} "
        text += f"für {i * 7 + 3} Kunden Programme gebaut und geprüft. "
        facts[f"F{i}"] = (text * 5)[:399] + "."
    kinds = [
        *(Place(kind="work", employer=f"Firma {i} GmbH") for i in range(8)),
        Place(kind="own_project"),
    ]
    places = {fact_id: kinds[i % 9] for i, fact_id in enumerate(facts)}
    me = Me(contact=INPUTS.me.contact, facts=facts, places=places)
    inputs = INPUTS.model_copy(update={"me": me})
    mine = "Seit 2015 kenne ich Kafka und Redis. Ich habe 24 und 38 Kunden betreut."

    start = time.process_time()
    [found, *_], claims = _check([mine] * 4, [], inputs)
    assert time.process_time() - start < 5
    assert found
    assert str(claims[0]) == 'paragraph 1: "24" is only in F3 (Firma 2)'
