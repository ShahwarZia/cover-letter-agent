from datetime import date
from pathlib import Path

import pytest

from cover_letter_agent.export.pdf import WholeLetter
from cover_letter_agent.inputs.load import load_sample
from cover_letter_agent.workflow.checks import find_problems


def _letter(text: str) -> WholeLetter:
    contact = load_sample().me.contact
    return WholeLetter(contact, ("Muster AG",), ("Neu",), text, date(2026, 3, 9))


def test_a_letter_on_one_page_is_fine() -> None:
    assert find_problems(_letter("Guten Tag")) == []


def test_a_second_page_is_a_problem() -> None:
    assert find_problems(_letter("Zeile\n" * 60)) == ["the letter needs 2 pages"]


def test_an_error_of_typst_is_left_to_the_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    layout = tmp_path / "letter.typ"
    layout.write_text("#let x = (")
    monkeypatch.setattr("cover_letter_agent.export.pdf.LAYOUT", layout)
    assert find_problems(_letter("Zeile\n" * 60)) == []
