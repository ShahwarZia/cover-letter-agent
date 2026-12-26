from collections.abc import Sequence
from datetime import date
from io import BytesIO
from pathlib import Path

import pytest
from pdfs import JPG, PNG, squeezed
from pypdf import PdfReader

from cover_letter_agent.export.pdf import (
    ExportError,
    WholeLetter,
    count_pages,
    letter_pdf,
    letter_pictures,
    pdf_name,
)
from cover_letter_agent.inputs.me import Contact

CONTACT = Contact(
    name="Mara Beispiel",
    street="Musterweg 1",
    city="10115 Berlin",
    email="mara.beispiel@example.org",
    phone="030 23125001",
)
RECIPIENT = ("Müller & Söhne GmbH", "Beispielallee 5", "10117 Berlin")
SUBJECT = ("Bewerbung als Entwicklerin für Web", "Referenznummer 10000-1234567890-S")


def _letter(text: str, recipient: Sequence[str] = RECIPIENT) -> WholeLetter:
    return WholeLetter(CONTACT, recipient, SUBJECT, text, date(2026, 3, 9))


def _read(letter: WholeLetter, signature: Path | None = None) -> PdfReader:
    return PdfReader(BytesIO(letter_pdf(letter, signature)))


def _text(text: str) -> str:
    """What stands between the subject and the name at the end."""
    [page] = _read(_letter(text)).pages
    letter = page.extract_text().partition(SUBJECT[1])[2].strip()
    assert letter.endswith(CONTACT.name)
    return letter.removesuffix(CONTACT.name).strip()


def test_the_pdf_holds_the_whole_letter_on_one_page() -> None:
    text = (
        "Sehr geehrte Damen und Herren,\n\n"
        "für große Straßen in Köln baue ich gern Übersichten.\n\n"
        "Mit freundlichen Grüßen"
    )
    reader = _read(_letter(text))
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
    [page] = _read(_letter("Guten Tag", recipient=())).pages
    assert "Guten Tag" in page.extract_text()


@pytest.mark.parametrize(("lines", "pages"), [(10, 1), (60, 2), (120, 3)])
def test_the_count_is_the_number_of_pages_in_the_pdf(lines: int, pages: int) -> None:
    letter = _letter("Zeile\n" * lines)
    assert len(_read(letter).pages) == pages
    assert count_pages(letter) == pages


def test_the_count_leaves_space_for_a_signature(tmp_path: Path) -> None:
    signature = tmp_path / "signature.png"
    signature.write_bytes(PNG)
    letter = _letter("Zeile\n" * 29)
    assert len(_read(letter).pages) == 1  # it just fits, but only without one
    assert len(_read(letter, signature).pages) == 2
    assert count_pages(letter) == 2
    assert len(letter_pictures(letter, signed=True)) == 2
    assert len(letter_pictures(letter, signed=False)) == 1


def test_a_picture_shows_that_the_font_has_no_emoji() -> None:
    """The PDF has a box with a cross there. So must the picture, or I notice it late.

    Two different emojis give the same picture then, because both are only the box.
    """

    def picture(sign: str) -> bytes:
        [page] = letter_pictures(_letter(f"Guten Tag {sign}"), signed=False)
        return page

    assert picture("🚀") == picture("🎉")
    assert picture("a") != picture("b")


def test_the_signature_is_in_the_pdf(tmp_path: Path) -> None:
    signature = tmp_path / "signature.png"
    signature.write_bytes(PNG)
    [page] = _read(_letter("Guten Tag"), signature).pages
    assert len(page.images) == 1
    [without] = _read(_letter("Guten Tag")).pages
    assert len(without.images) == 0


def test_a_jpg_with_the_name_of_a_png_is_refused(tmp_path: Path) -> None:
    """Typst goes by the name of the file, so it refuses a renamed photo.

    If a later version looks into the file instead, the place and the time of the photo
    would get into the PDF. Then ``find_signature`` has to look into it too.
    """
    jpg, png = tmp_path / "signature.jpg", tmp_path / "signature.png"
    jpg.write_bytes(JPG)
    png.write_bytes(JPG)
    letter = _letter("Guten Tag")
    assert len(_read(letter, jpg).pages[0].images) == 1  # Typst can read this photo
    with pytest.raises(ExportError) as caught:
        letter_pdf(letter, png)
    assert str(caught.value).startswith(f"{png}: can't be read as a PNG: failed to dec")


def test_a_typst_error_is_an_export_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    layout = tmp_path / "letter.typ"
    layout.write_text("#let x = (")
    monkeypatch.setattr("cover_letter_agent.export.pdf.LAYOUT", layout)
    with pytest.raises(ExportError, match="^Typst can't make the PDF: unclosed del"):
        letter_pdf(_letter("Guten Tag"), None)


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
