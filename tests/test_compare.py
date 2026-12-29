from datetime import date

import pytest

from cover_letter_agent.claims.check import Claim, check_paragraphs
from cover_letter_agent.inputs.load import Inputs, load_sample
from cover_letter_agent.inputs.me import Me, Place
from cover_letter_agent.writer.types import Paragraph

SAMPLE = load_sample()
WEB = Place(kind="work", employer="Muster Web GmbH, Berlin")
SHOP = Place(kind="work", employer="BSA AG")  # looks like a technology
OWN = Place(kind="own_project")
EDUCATION = Place(kind="education")


def _inputs(facts: dict[str, tuple[Place, str]], *skills: str) -> Inputs:
    return Inputs(
        job=SAMPLE.job,
        profile=SAMPLE.profile.model_copy(update={"skills": skills}),
        me=Me(
            contact=SAMPLE.me.contact,
            facts={fact_id: text for fact_id, (_, text) in facts.items()},
            places={fact_id: place for fact_id, (place, _) in facts.items()},
        ),
    )


FACTS = {
    "F1": (WEB, "Von Oktober 2021 bis Dezember 2023 war ich Entwicklerin."),
    "F2": (WEB, "Ich habe einen Planer für 40 Büros mitentwickelt (Vue 3, NestJS)."),
    "F3": (
        SHOP,
        "Von Januar 2024 bis Dezember 2025 habe ich einen Shop gebaut (MySQL).",
    ),
    "F4": (OWN, "Ich habe eine App gebaut (Vue 3, KI, RAG)."),
    "F5": (
        EDUCATION,
        "Meine Bachelorarbeit habe ich bei Muster Web geschrieben (Python).",
    ),
    "F6": (Place(kind="about_me"), "Ich plane gern. Ich habe erst 12 Büros besucht."),
    "F7": (OWN, "Ich entwickle einen Bot mit einem Sprachmodell (GitLab CI)."),
    "F8": (EDUCATION, "Ich habe einen Bachelor."),
}
INPUTS = _inputs(FACTS, "LangGraph")


def _paragraph(facts: str, text: str) -> Paragraph:
    return Paragraph(facts=tuple(facts.split()), text=text)


def _problems(*paragraphs: Paragraph, inputs: Inputs = INPUTS) -> list[str]:
    return [str(claim) for claim in _claims(*paragraphs, inputs=inputs)]


def _claims(*paragraphs: Paragraph, inputs: Inputs = INPUTS) -> list[Claim]:
    """As the writer gave them: nobody has changed one."""
    texts = [paragraph.text for paragraph in paragraphs]
    return check_paragraphs(texts, paragraphs, inputs, today=date(2026, 12, 25)).claims


INTRO = _paragraph("F5", "Ich habe einen Bachelor.")


@pytest.mark.parametrize(
    ("facts", "text", "problem"),
    [
        ("", "Ich baue gern Apps.", "it names no fact"),
        ("F6 F99", "Ich plane gern.", "there is no fact F99"),
        (
            "F1 F3",
            "Bei der Muster Web GmbH habe ich einen Shop gebaut.",
            "it uses F3 from BSA, but names only Muster Web",
        ),
        (
            "F3",
            "Bei Muster Web habe ich einen Shop gebaut.",
            "it names Muster Web, but no fact from there",
        ),
        (
            "F1",
            "Bei Muster Web war ich gern. Danach war ich bei der BSA AG.",
            "it names BSA, but no fact from there",
        ),
        (
            "F4",
            "Eigenständig habe ich eine App für Stellenanzeigen gebaut.",
            "it uses an own project (F4), but doesn't say so",
        ),
        (
            "F1 F2",
            "Ich habe einen Planer für Büros entwickelt.",
            'it says "entwickelt", but the fact says "mitentwickelt" (F2)',
        ),
        (
            "F2 F3",
            "Bei Muster Web entwickelte ich einen Planer. Danach war ich bei BSA.",
            'it says "entwickelt", but the fact says "mitentwickelt" (F2)',
        ),
        (
            "F1 F2",
            "Dort habe ich mit React gearbeitet.",
            "React is not in F1, F2",
        ),
        (
            "F2 F3",
            "Bei Muster Web gab es viel zu tun, und ich habe dort MySQL gelernt. "
            "Danach war ich bei BSA.",
            "MySQL is not in any fact of Muster Web",
        ),
        (
            "F1",
            "Das Programm läuft in 50 Büros.",
            "the number 50 is not in any fact of Muster Web",
        ),
        (
            "F1 F3",
            "Bei BSA war ich ab 2021. Vorher war ich bei Muster Web.",
            "the number 2021 is not in any fact of BSA",
        ),
        (
            "F1 F6",
            "Dort war ich vier Jahre.",
            '"vier Jahre" doesn\'t follow from any fact of Muster Web or about_me',
        ),
        # The fact has October 2021 and December 2023, so each part of it is there.
        (
            "F1",
            "Dort war ich von Oktober 2021 bis Dezember 2021.",
            "Dezember 2021 is not in any fact of Muster Web",
        ),
        (
            "F1",
            "Dort war ich von 11/2021 bis 12/2023.",
            "11/2021 is not in any fact of Muster Web",
        ),
        # With another year, the year alone is reported.
        (
            "F1",
            "Dort war ich ab Oktober 2020.",
            "the number 2020 is not in any fact of Muster Web",
        ),
    ],
)
def test_a_false_claim(facts: str, text: str, problem: str) -> None:
    assert _problems(INTRO, _paragraph(facts, text)) == [f"paragraph 2: {problem}"]


@pytest.mark.parametrize(
    ("facts", "text"),
    [
        ("F1 F3", "Ich habe vier Jahre als Entwicklerin gearbeitet."),
        ("F1 F3", "Erst war ich zwei Jahre bei Muster Web, dann bei der BSA AG."),
        (
            "F1 F3",
            "Bei Muster Web war ich Entwicklerin. "
            "Dort war ich bis 2023, danach bis 2025 bei BSA.",
        ),
        ("F2", "Von 2021 bis 2023 habe ich mit Vue.js an einem Planer gearbeitet."),
        ("F2", "Im Team haben wir einen Planer für 40 Büros entwickelt."),
        ("F2 F3", "Den Planer habe ich mitentwickelt, den Shop habe ich entwickelt."),
        ("F2 F3", "Erst kam ein Planer für 40 Büros, danach ein Shop mit MySQL."),
        ("F2 F7", "In einem eigenen Projekt habe ich einen Bot entwickelt."),
        ("F7", "Privat baue ich einen Bot mit einem LLM und mit CI/CD."),
        ("F2 F4", "Bei Muster Web gab es NestJS, in einem eigenen Projekt auch RAG."),
        ("F2 F6", "Für Muster Web habe ich erst 12 Büros besucht."),
        ("F5", "Bei Muster Web habe ich in meiner Bachelorarbeit Python benutzt."),
        ("F3", "Sie arbeiten mit Kubernetes. Das möchte ich gern lernen."),
        ("L1", "Ich spreche sehr gut Englisch."),
        ("F1", "Dort war ich von Oktober 2021 bis Dezember 2023."),
        ("F1", "Dort war ich von 10/2021 bis zum 31.12.2023."),
        ("F1", "Dort war ich von 2021 bis Dez. 2023."),
    ],
)
def test_a_true_paragraph(facts: str, text: str) -> None:
    assert _problems(INTRO, _paragraph(facts, text)) == []


def test_the_first_paragraph_may_name_all_my_technologies() -> None:
    """It says what draws me to the job. RAG is in a fact, LangGraph is a skill."""
    rag = _paragraph("F1", "Mir gefällt, dass ich bei Ihnen RAG benutzen kann.")
    assert _problems(rag, rag) == ["paragraph 2: RAG is not in F1"]

    skill = _paragraph("F1", "Mich reizt die Arbeit mit LangGraph.")
    assert _problems(skill, skill) == ["paragraph 2: LangGraph is not in F1"]

    react = _paragraph("F1", "Mir gefällt, dass ich bei Ihnen React benutzen kann.")
    assert _problems(react) == ["paragraph 1: React is not in any fact or skill"]


@pytest.mark.parametrize(
    ("text", "technology"),
    [
        ("Bei Muster Web habe ich mit MySQL gearbeitet.", "MySQL"),
        ("Seit 2021 arbeite ich mit MySQL.", "MySQL"),
        ("Ich habe zwei Jahre Erfahrung mit MySQL.", "MySQL"),
        ("Ich habe zwei Jahre Erfahrung mit LangGraph.", "LangGraph"),
    ],
)
def test_but_not_together_with_the_wrong_employer_or_time(
    text: str, technology: str
) -> None:
    assert _problems(_paragraph("F1", text)) == [
        f"paragraph 1: {technology} is not in any fact of Muster Web"
    ]


def test_the_first_paragraph_may_count_all_my_jobs() -> None:
    """Even if the model names only one of them, the sentence is true."""
    intro = _paragraph("F1", "Ich bin Entwicklerin mit vier Jahren Erfahrung.")
    assert _problems(intro, intro) == [
        'paragraph 2: "vier Jahren" doesn\'t follow from any fact of Muster Web'
    ]


@pytest.mark.parametrize(
    ("facts", "text", "problem"),
    [
        (
            "F2",
            "Bei Muster Web war ich vier Jahre.",
            '"vier Jahre" doesn\'t follow from any fact of Muster Web',
        ),
        (
            "F2",
            "Ich habe vier Jahre mit Vue gearbeitet.",
            '"vier Jahre" with Vue doesn\'t follow from any fact of Muster Web',
        ),
        (
            "F1 F4",
            "Privat habe ich vier Jahre mit RAG gearbeitet.",
            '"vier Jahre" doesn\'t follow from any fact of Muster Web or own projects',
        ),
    ],
)
def test_but_not_for_one_place_or_one_technology(
    facts: str, text: str, problem: str
) -> None:
    assert _problems(_paragraph(facts, text)) == [f"paragraph 1: {problem}"]


# Four years without Python, and Python without a date.
TWO_JOBS = _inputs(
    {
        "F1": (WEB, "Von Januar 2020 bis Dezember 2023 war ich Entwicklerin (Vue 3)."),
        "F2": (SHOP, "Ich habe Berichte automatisiert (Python)."),
        "F3": (EDUCATION, "Von 2015 bis 2020 habe ich an der FHX studiert (Python)."),
        "F4": (EDUCATION, "Ich habe einen Bachelor."),
    }
)


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (
            "Ich habe vier Jahre Erfahrung mit Python.",
            '"vier Jahre" with Python doesn\'t follow from any fact of BSA',
        ),
        (
            "Ich habe vier Jahre Erfahrung mit Vue und Python.",
            '"vier Jahre" with Python doesn\'t follow from any fact of BSA',
        ),
        (
            "Seit 2020 arbeite ich mit Python.",
            "the number 2020 with Python is not in any fact of BSA",
        ),
    ],
)
def test_a_time_with_a_technology_counts_only_where_i_used_it(
    text: str, problem: str
) -> None:
    paragraph = _paragraph("F1 F2 F3", text)
    assert _problems(paragraph, paragraph, inputs=TWO_JOBS) == [
        f"paragraph 1: {problem}",
        f"paragraph 2: {problem}",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Ich habe vier Jahre Erfahrung mit Vue.",
        "Ich habe vier Jahre Berufserfahrung und einen Bachelor von der FHX.",
        "Erst war ich vier Jahre bei Muster Web, dann bei BSA, wo es Python gab.",
        "Ich war vier Jahre angestellt, und in eigenen Projekten nutze ich Python.",
        "Ich habe fünf Jahre studiert.",
        "Seit 2020 arbeite ich mit Vue.",
        "Seit 2020 war ich bei Muster Web, dann bei BSA, wo es Python gab.",
        "Seit 2020 bin ich angestellt, und in eigenen Projekten nutze ich Python.",
        "Seit 2020 bin ich Entwicklerin, und im Studium habe ich Python gelernt.",
    ],
)
def test_a_true_time_next_to_a_technology(text: str) -> None:
    paragraph = _paragraph("F1 F2 F3", text)
    assert _problems(paragraph, paragraph, inputs=TWO_JOBS) == []


# Python and PHP only in the studies. PHP is also a skill.
STUDIES = _inputs(
    {
        "F1": (WEB, "Von Januar 2020 bis Dezember 2023 war ich Entwicklerin (Vue 3)."),
        "F2": (EDUCATION, "An der FHX habe ich mit Python und PHP gearbeitet."),
        "F3": (EDUCATION, "Ich habe einen Bachelor."),
    },
    "PHP",
)


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (
            "Ich habe vier Jahre Erfahrung mit Python.",
            '"vier Jahre" with Python doesn\'t follow from any fact of education',
        ),
        (
            "Ich habe vier Jahre Erfahrung mit PHP und einen Bachelor.",
            '"vier Jahre" with PHP doesn\'t follow from any fact of education',
        ),
        (
            "Seit 2020 arbeite ich mit Python.",
            "the number 2020 with Python is not in any fact of education",
        ),
    ],
)
def test_a_technology_from_my_studies_shows_no_time_in_a_job(
    text: str, problem: str
) -> None:
    paragraph = _paragraph("F1 F2", text)
    assert _problems(paragraph, inputs=STUDIES) == [f"paragraph 1: {problem}"]


@pytest.mark.parametrize(
    "text",
    [
        "Ich habe vier Jahre Berufserfahrung und einen Bachelor von der FHX.",
        "Ich habe vier Jahre Berufserfahrung und im Studium Python gelernt.",
        "Seit 2020 bin ich Entwicklerin, und PHP kenne ich aus meiner Bachelorarbeit.",
        "Seit 2020 bin ich Entwicklerin. Während des Masters 2020 gab es auch Python.",
        "In einer Ausbildung lernte ich Python, und seit 2020 bin ich Entwicklerin.",
    ],
)
def test_but_not_if_it_is_a_school_or_the_sentence_names_the_studies(text: str) -> None:
    assert _problems(_paragraph("F1 F2", text), inputs=STUDIES) == []


@pytest.mark.parametrize(
    ("facts", "text", "words"),
    [
        ("F1", "Das Programm läuft in 52.000 Büros.", ["52.000"]),
        ("F2", "Ich habe den Planer mit\nReact gebaut.", ["React"]),
        ("F1", "Dort war ich sieben\nJahre.", ["sieben\nJahre"]),
        ("F2", "Entwickelte ich einen Planer?", ["Entwickelte"]),
        ("F1", "Ich war bei MUSTER  WEB und bei der BSA AG.", ["BSA"]),
        ("F4", "In einem Projekt habe ich eine App gebaut.", [""]),
    ],
)
def test_a_claim_names_the_words_as_they_stand_in_the_letter(
    facts: str, text: str, words: list[str]
) -> None:
    assert [claim.words for claim in _claims(_paragraph(facts, text))] == words


def test_two_companies_without_a_fact_are_two_claims() -> None:
    paragraph = _paragraph("F4", "Privat war ich bei Muster Web und bei BSA.")
    assert [(claim.words, claim.reason) for claim in _claims(paragraph)] == [
        ("BSA", "it names BSA, but no fact from there"),
        ("Muster Web", "it names Muster Web, but no fact from there"),
    ]


def test_each_problem_is_there_once() -> None:
    paragraph = _paragraph("F1", "Ich kann React. Mit React baue ich Apps.")
    assert _problems(INTRO, paragraph) == ["paragraph 2: React is not in F1"]


def test_a_run_saved_before_facts_had_a_place() -> None:
    """Nobody knows the employers, so only the facts and their IDs count."""
    me = INPUTS.me.model_copy(update={"places": {}})
    old = INPUTS.model_copy(update={"me": me})
    paragraph = _paragraph("F1", "Bei Muster Web war ich ab 2024 mit MySQL.")
    assert _problems(INTRO, paragraph, inputs=old) == [
        "paragraph 2: MySQL is not in F1"
    ]
