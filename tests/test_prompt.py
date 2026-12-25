from dataclasses import replace

import pytest
from job_match_agent.profile import Language

from cover_letter_agent.inputs.job import Job
from cover_letter_agent.inputs.me import Place
from cover_letter_agent.writer.prompt import (
    all_facts,
    system_prompt,
    user_prompt,
    with_facts,
)
from cover_letter_agent.writer.types import LetterRequest, Paragraph

WORK = Place(kind="work", employer="Muster Web GmbH")
REQUEST = LetterRequest(
    job=Job(
        ref="10000-1234567890-S",
        title="Softwareentwickler (m/w/d)",
        employer="Beispiel GmbH",
        text="Wir suchen Verstärkung.\n- Vue 3",
    ),
    languages=(
        Language(language="Deutsch", level="B2"),
        Language(language="Englisch", level="C1"),
    ),
    facts={
        "F1": "Ich habe für Werkstätten entwickelt.",
        "F2": "Ich lerne Rust.",
        "F3": "Ich habe einen Bachelor in Medieninformatik.",
        "F4": "Ich habe Formulare gebaut.",
        "F5": "Ich habe Tests geschrieben.",
        "F6": "Ich frage gern die Leute, die ein Programm benutzen.",
    },
    places={
        "F1": WORK,
        "F2": Place(kind="own_project"),
        "F3": Place(kind="education"),
        "F4": WORK,
        "F5": Place(kind="work", employer="Beispiel Shop AG"),
        "F6": Place(kind="about_me"),
    },
    previous="",
    comment="",
    problems=(),
)
PROMPT = """\
Job: Softwareentwickler (m/w/d)
Company: Beispiel GmbH

<ad>
Wir suchen Verstärkung.
- Vue 3
</ad>

<facts>
Muster Web GmbH (employer):
F1: Ich habe für Werkstätten entwickelt.
F4: Ich habe Formulare gebaut.

Own projects (no employer):
F2: Ich lerne Rust.

Education:
F3: Ich habe einen Bachelor in Medieninformatik.

Beispiel Shop AG (employer):
F5: Ich habe Tests geschrieben.

About the applicant:
F6: Ich frage gern die Leute, die ein Programm benutzen.

Languages:
L1: Sprachen: Deutsch gut, Englisch sehr gut
</facts>"""


def test_the_facts_of_one_place_stand_together() -> None:
    assert user_prompt(REQUEST) == PROMPT


def test_the_rules_name_the_heading_of_the_facts_about_me() -> None:
    """With another name there, the letter would not say how you work."""
    assert "\n\nAbout the applicant:\n" in user_prompt(REQUEST)
    assert '"About the applicant"' in system_prompt(())


def test_a_send_back_adds_the_last_letter_and_the_comment() -> None:
    request = replace(
        REQUEST,
        previous="seit 2022 baue ich Webanwendungen.\n\nIch lerne Rust.",
        comment="Bitte kürzer.",
    )
    assert user_prompt(request) == (
        f"{PROMPT}\n\n"
        "<letter>\nseit 2022 baue ich Webanwendungen.\n\nIch lerne Rust.\n</letter>\n\n"
        "This letter goes back to you:\nThe applicant's comment: Bitte kürzer.\n"
        "Write it again and do what is asked. Keep what is fine. If the applicant's "
        "comment and a rule about length, content or sound disagree, the comment wins. "
        "Everything must still be true. The letter has 8 words now."
    )


def test_a_correction_adds_the_problems_and_the_facts_of_each_paragraph() -> None:
    paragraphs = [
        Paragraph(facts=("F1", "F4"), text="Seit 2018 baue ich Formulare."),
        Paragraph(facts=("F2",), text="Ich lerne Rust."),
    ]
    request = replace(
        REQUEST,
        previous=with_facts(paragraphs),
        problems=(
            "paragraph 1: the number 2018 is not in any fact of Muster Web",
            "401 words, more than the limit of 400",
        ),
    )
    assert user_prompt(request) == (
        f"{PROMPT}\n\n"
        "<letter>\n"
        '<paragraph number="1" facts="F1, F4">\n'
        "Seit 2018 baue ich Formulare.\n"
        "</paragraph>\n"
        '<paragraph number="2" facts="F2">\n'
        "Ich lerne Rust.\n"
        "</paragraph>\n"
        "</letter>\n\n"
        "This letter goes back to you. A program checked it and found these problems:\n"
        "- paragraph 1: the number 2018 is not in any fact of Muster Web\n"
        "- 401 words, more than the limit of 400\n"
        "Correct only these problems. Keep every other sentence word for word, and add "
        "nothing new. If another fact shows what a paragraph says, add the ID of that "
        "fact to the paragraph. If no fact shows it, write only what the facts say, or "
        "leave it out. Answer with all paragraphs, also with those that have no "
        "problem."
    )


def test_a_run_saved_before_facts_had_a_place() -> None:
    request = replace(REQUEST, places={}, languages=(), facts={"F1": "Ich lerne Rust."})
    assert user_prompt(request).endswith(
        "<facts>\nPlace not known:\nF1: Ich lerne Rust.\n</facts>"
    )
    assert all_facts(request.facts, request.languages) == {"F1": "Ich lerne Rust."}


@pytest.mark.parametrize(
    ("level", "words"),
    [
        ("A1", " Grundkenntnisse"),
        ("A2", " Grundkenntnisse"),
        ("B1", " mittlere Kenntnisse"),
        ("B2 (telc)", " gut"),
        ("Niveau C1", " sehr gut"),
        ("C2", " fließend"),
        ("Muttersprache", " fließend"),
        ("seit der Schule", ""),
        (None, ""),
    ],
)
def test_a_language_has_words_and_no_level(level: str | None, words: str) -> None:
    facts = all_facts(REQUEST.facts, [Language(language="Spanisch", level=level)])
    assert facts["L1"] == f"Sprachen: Spanisch{words}"


@pytest.mark.parametrize(
    ("languages", "level"),
    [
        ([Language(language="Deutsch", level="C1")], "C1"),
        ([Language(language="German", level="gut")], "B2"),
        ([Language(language="Deutsch", level=None)], "B2"),
        ([Language(language="Englisch", level="C1")], "B2"),
        ([], "B2"),
    ],
)
def test_the_rules_name_my_level_of_german(
    languages: list[Language], level: str
) -> None:
    rules = system_prompt(languages)
    assert f"\n- The applicant's German is on level {level}: common words" in rules
    assert "{" not in rules
