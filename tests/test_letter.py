import pytest

from cover_letter_agent.letter import letter_text, only_paragraphs

LETTER = """\
Sehr geehrte Damen und Herren,

seit 2022 baue ich Webanwendungen.

Im Frühling habe ich eine App gebaut.

Über eine Einladung zu einem Gespräch freue ich mich.

Mit freundlichen Grüßen"""


def test_only_the_first_word_of_the_letter_is_small() -> None:
    paragraphs = [
        "Seit 2022 baue ich Webanwendungen.",
        "im Frühling habe ich eine App gebaut.",
    ]
    assert letter_text(paragraphs) == LETTER


@pytest.mark.parametrize(
    "start",
    [
        "Software zu bauen macht mir Freude.",
        "Ihre App kenne ich.",
        "„Seit 2022“ steht in meinem Lebenslauf.",
    ],
)
def test_a_noun_and_a_form_of_sie_keep_their_capital_letter(start: str) -> None:
    assert f"\n\n{start}\n\n" in letter_text([start])


def test_the_paragraphs_of_a_letter() -> None:
    assert only_paragraphs(LETTER) == (
        "seit 2022 baue ich Webanwendungen.\n\nIm Frühling habe ich eine App gebaut."
    )


def test_what_i_wrote_myself_stays() -> None:
    mine = "Sehr geehrte Frau Muster,\n \nich baue Webanwendungen.\n\nViele Grüße"
    assert only_paragraphs(mine) == (
        "Sehr geehrte Frau Muster,\n\nich baue Webanwendungen.\n\nViele Grüße"
    )


def test_before_the_first_draft_there_is_no_paragraph() -> None:
    assert only_paragraphs("") == ""
