from collections.abc import Sequence
from datetime import date
from io import BytesIO
from pathlib import Path

import pytest
from pdfs import squeezed
from pypdf import PdfReader

from cover_letter_agent.export.pdf import ExportError, letter_pdf, pdf_name
from cover_letter_agent.inputs.me import Contact
from cover_letter_agent.letter import letter_text
from cover_letter_agent.workflow.checks import MAX_WORDS

CONTACT = Contact(
    name="Mara Beispiel",
    street="Musterweg 1",
    city="10115 Berlin",
    email="mara.beispiel@example.org",
    phone="030 23125001",
)
RECIPIENT = ("Müller & Söhne GmbH", "Beispielallee 5", "10117 Berlin")
SUBJECT = ("Bewerbung als Entwicklerin für Web", "Referenznummer 10000-1234567890-S")


def _read(text: str, recipient: Sequence[str] = RECIPIENT) -> PdfReader:
    day = date(2026, 3, 9)
    return PdfReader(BytesIO(letter_pdf(CONTACT, recipient, SUBJECT, text, day)))


def _text(text: str) -> str:
    """What stands between the subject and the name at the end."""
    [page] = _read(text).pages
    letter = page.extract_text().partition(SUBJECT[1])[2].strip()
    assert letter.endswith(CONTACT.name)
    return letter.removesuffix(CONTACT.name).strip()


def test_the_pdf_holds_the_whole_letter_on_one_page() -> None:
    text = (
        "Sehr geehrte Damen und Herren,\n\n"
        "für große Straßen in Köln baue ich gern Übersichten.\n\n"
        "Mit freundlichen Grüßen"
    )
    reader = _read(text)
    [page] = reader.pages
    assert squeezed(page.extract_text()) == squeezed(
        "Mara Beispiel"
        "Musterweg 1 · 10115 Berlin"
        "mara.beispiel@example.org · 030 23125001"
        "Müller & Söhne GmbH Beispielallee 5 10117 Berlin"
        "09.03.2026"
        "Bewerbung als Entwicklerin für Web"
        "Referenznummer 10000-1234567890-S"
        f"{text}"
        "Mara Beispiel"
    )
    assert reader.metadata is not None
    assert reader.metadata.title == "Bewerbung als Entwicklerin für Web"
    assert reader.metadata.author == "Mara Beispiel"


def test_a_line_break_inside_a_paragraph_stays() -> None:
    assert _text("Zeile eins\nZeile zwei\n \nAbsatz zwei").splitlines() == [
        "Zeile eins",
        "Zeile zwei",
        "Absatz zwei",
    ]


def test_nothing_in_a_text_is_run_as_typst_code() -> None:
    text = r'#let x = 1 *fett* $5 + 5$ _a_ @b <c> [d] \ // "e" https://example.org'
    assert _text(text) == text


def test_a_tab_keeps_two_words_apart() -> None:
    assert _text("Vue\tund\tTypeScript") == "Vue und TypeScript"


def test_a_letter_without_a_company_is_fine() -> None:
    [page] = _read("Guten Tag", recipient=()).pages
    assert "Guten Tag" in page.extract_text()


def test_a_normal_letter_at_the_limit_of_words_fits_on_one_page() -> None:
    """Many short paragraphs or a very long title can still need a second one."""
    paragraph = "Ich spreche fließend Deutsch und sehr gut Englisch. " * 9
    text = letter_text([paragraph] * 4)
    assert len(text.split()) > MAX_WORDS  # just above it
    assert len(_read(text).pages) == 1


def test_a_typst_error_is_an_export_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    layout = tmp_path / "letter.typ"
    layout.write_text("#let x = (")
    monkeypatch.setattr("cover_letter_agent.export.pdf.LAYOUT", layout)
    with pytest.raises(ExportError, match="^Typst can't make the PDF: unclosed del"):
        _read("Guten Tag")


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Mara Beispiel", "Anschreiben_Mara_Beispiel.pdf"),
        ("Dr. Jörg Groß-Beispiel", "Anschreiben_Dr_Jörg_Groß-Beispiel.pdf"),
        ("../Mara/Beispiel (B.Sc.)", "Anschreiben_Mara_Beispiel_B_Sc.pdf"),
    ],
)
def test_the_file_name_holds_only_letters_digits_hyphens_and_underscores(
    name: str, expected: str
) -> None:
    assert pdf_name(name) == expected
