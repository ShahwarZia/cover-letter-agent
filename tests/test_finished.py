"""A degree that I don't have, a job that has ended, and a gap that is none."""

from datetime import date

import pytest
from person import INPUTS, LETTER

from cover_letter_agent.claims.check import check_paragraphs, real_gaps
from cover_letter_agent.claims.degrees import shows_degree
from cover_letter_agent.demo.files import ME_FILE, PROFILE_FILE
from cover_letter_agent.inputs.load import Inputs, load_sample
from cover_letter_agent.inputs.me import load_me
from cover_letter_agent.writer.types import Paragraph

TODAY = date(2026, 12, 27)


def _with_fact(fact_id: str, text: str) -> Inputs:
    me = INPUTS.me.model_copy(update={"facts": INPUTS.me.facts | {fact_id: text}})
    return INPUTS.model_copy(update={"me": me})


def _reasons(text: str, inputs: Inputs = INPUTS) -> list[str]:
    """For a paragraph that I have typed."""
    claims = check_paragraphs([text], LETTER, inputs, TODAY).claims
    return [claim.reason for claim in claims]


@pytest.mark.parametrize(
    "text",
    [
        "Ich habe einen Master in Informatik.",
        "Ich habe im Mai 2020 meinen Master in Informatik abgeschlossen.",
        "Ich habe einen Master im Bereich Informatik.",
        "Ich habe einen Master in Informatik und suche gerade eine neue Stelle.",
        "Ich habe einen Master in Informatik und mache gern Sport.",
        "Ich habe gerade meinen Master in Informatik abgeschlossen.",
        "Mit meinem Master in Informatik suche ich derzeit eine Stelle in Kiel.",
        "Ich konnte meinen Master in Informatik erfolgreich abschließen.",
    ],
)
def test_a_degree_that_no_fact_shows(text: str) -> None:
    assert '"Master" is in none of your facts' in _reasons(text)


@pytest.mark.parametrize(
    "text",
    [
        "Ich mache gerade meinen Master in Informatik.",
        "Derzeit absolviere ich meinen Master in Informatik.",
        "Neben meinem Master arbeite ich als Werkstudentin.",
        "Im Master beschäftige ich mich mit Sprachmodellen.",
        "Im Mai 2027 schließe ich meinen Master ab.",
        "Meinen Master werde ich im Mai 2027 abschließen.",
        "Meinen Master mache ich in Kiel.",
        "Ich bin Scrum Master.",
    ],
)
def test_a_degree_that_i_dont_claim_to_have(text: str) -> None:
    assert not any("Master" in reason for reason in _reasons(text))


def test_a_fact_with_a_finished_and_an_unfinished_degree() -> None:
    fact = "Im Mai 2014 habe ich meinen Bachelor abgeschlossen und mache gerade meinen "
    inputs = _with_fact("F13", f"{fact}Master.")
    text = "2014 habe ich meinen Bachelor in Medieninformatik abgeschlossen."
    assert _reasons(text, inputs) == []


@pytest.mark.parametrize(
    ("fact", "shown"),
    [
        ("Ich habe einen Masterabschluss in Informatik.", True),
        ("Derzeit Master in Informatik.", False),
        ("Ich studiere im Master Informatik.", False),
        ("Ich schreibe gerade meine Masterarbeit.", False),
    ],
)
def test_what_a_fact_shows(fact: str, shown: bool) -> None:
    assert shows_degree(fact, "Master") == shown


def test_a_writer_cant_hide_a_degree_by_naming_no_fact() -> None:
    paragraph = Paragraph(facts=(), text="Ich habe einen Master.")
    claims = check_paragraphs([paragraph.text], [paragraph], INPUTS, TODAY).claims
    assert [claim.words for claim in claims] == ["", "Master"]


RUNNING = "Seit 2022 arbeite ich bei der Muster Praxissoftware GmbH."


@pytest.mark.parametrize(
    "text",
    [
        "Zurzeit arbeite ich bei der Muster Praxissoftware GmbH.",
        "Derzeit arbeite ich als Softwareentwicklerin.",
        "Im Moment arbeite ich für Beispiel Daten.",
        "Ich arbeite aktuell bei Muster Praxissoftware.",
    ],
)
def test_a_job_that_has_ended(text: str) -> None:
    assert any("but this job has an end" in reason for reason in _reasons(text))


@pytest.mark.parametrize(
    ("text", "inputs"),
    [
        ("Zurzeit arbeite ich an einem eigenen Projekt.", INPUTS),
        ("Im Moment suche ich eine neue Stelle.", INPUTS),
        ("Zurzeit arbeite ich als Entwicklerin.", _with_fact("F1", RUNNING)),
        # It ends after today, so I still work there.
        (
            "Zurzeit arbeite ich bei Muster Praxissoftware.",
            _with_fact("F1", "Von April 2020 bis Juni 2027 arbeite ich dort."),
        ),
    ],
    ids=["own-project", "search", "running", "ends-later"],
)
def test_a_job_that_i_still_have(text: str, inputs: Inputs) -> None:
    assert not any("has an end" in reason for reason in _reasons(text, inputs))


@pytest.mark.parametrize(
    "sentence",
    [
        "Zurzeit arbeite ich als Softwareentwicklerin.",
        "Aktuell arbeite ich bei der Muster Praxissoftware GmbH.",
    ],
)
def test_what_the_model_wrote_about_the_job_of_the_demo(sentence: str) -> None:
    profile = load_sample().profile.model_validate_json(PROFILE_FILE.read_bytes())
    inputs = INPUTS.model_copy(update={"me": load_me(ME_FILE), "profile": profile})
    paragraph = Paragraph(facts=("F1",), text=sentence)
    claims = check_paragraphs([sentence], [paragraph], inputs, TODAY).claims
    assert [claim.reason.split(", ")[-1] for claim in claims] == [
        "but this job has an end (F1)"
    ]


def test_only_real_gaps_stay() -> None:
    no_gaps = [
        "Python",
        "Kenntnisse in Vue 3",
        "Erfahrung mit Python und MySQL",
        "TypeScript-Kenntnisse",
        "Grundkenntnisse in Docker",
    ]
    gaps = [
        "Kubernetes",
        "Python und Kubernetes",
        "Fünf Jahre Berufserfahrung mit Python",
        "Teamleitung von Python-Entwicklern",
        "Kundenbetreuung",
    ]
    assert real_gaps([*no_gaps, *gaps], INPUTS, TODAY) == gaps
