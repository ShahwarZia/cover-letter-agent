import pytest

from cover_letter_agent.letter import letter_text, only_paragraphs, split_parts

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


MINE = (
    "Sehr geehrte Frau Muster,\n \nich baue Webanwendungen.\n\n"
    "Ich freue mich auf Ihre Antwort.\n\nViele Grüße"
)


def test_what_i_wrote_around_the_paragraphs_stays_in_the_next_letter() -> None:
    parts = split_parts(MINE)
    assert only_paragraphs(MINE) == "ich baue Webanwendungen."
    assert letter_text(["Ich baue Apps."], parts) == (
        "Sehr geehrte Frau Muster,\n\nich baue Apps.\n\n"
        "Ich freue mich auf Ihre Antwort.\n\nViele Grüße"
    )


def test_after_a_salutation_with_an_exclamation_mark_comes_a_capital() -> None:
    parts = split_parts("Hallo Frau Muster!\n\nIch baue.\n\nViele Grüße")
    text = letter_text(["ich baue Apps."], parts)
    assert text.startswith("Hallo Frau Muster!\n\nIch baue Apps.")


def test_a_letter_without_these_lines_gets_them() -> None:
    parts = split_parts("Ich baue Webanwendungen und Apps mit viel Freude.")
    assert letter_text(["Ich baue Apps."], parts) == letter_text(["Ich baue Apps."])


def test_before_the_first_draft_there_is_no_paragraph() -> None:
    assert only_paragraphs("") == ""
