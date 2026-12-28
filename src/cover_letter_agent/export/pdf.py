"""The PDF of an approved letter.

Typst makes it, a program that turns a layout and some data into a document. The
layout is ``letter.typ``. The package ``typst`` holds the whole program, so there is
nothing else to install.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal, cast

import typst
from job_match_agent.output import clean

from cover_letter_agent.inputs.me import Contact
from cover_letter_agent.text import clean_lines

LAYOUT = Path(__file__).with_name("letter.typ")
FONTS = Path(__file__).with_name("fonts")
# An empty picture. In the layout, every picture is as high as a signature.
BLANK = Path(__file__).with_name("blank.svg")


class ExportError(Exception):
    """The file can't be made or written.

    Not a plain ``OSError``, because a writer can raise one too (``TimeoutError``
    is one), and there it is a bug.
    """


@dataclass(frozen=True)
class WholeLetter:
    """All that stands in the PDF, except a signature."""

    contact: Contact
    recipient: Sequence[str]
    subject: Sequence[str]
    text: str
    day: date


def pdf_name(name: str) -> str:
    """The company sees it. So it has your name in it and not the ID of the run."""
    return f"Anschreiben_{re.sub(r'[^\w-]+', '_', name).strip('_')}.pdf"


def letter_pdf(letter: WholeLetter, signature: Path | None) -> bytes:
    """Raises ``ExportError``."""
    # A list comes only from pictures of several pages, and None only if Typst writes
    # the file itself.
    return cast(bytes, _compile(letter, "pdf", signature))


def letter_pictures(letter: WholeLetter, *, signed: bool) -> list[bytes]:
    """The pages of the PDF as pictures (SVG). Raises ``ExportError``.

    They never show a signature. With ``signed`` they leave space for one.
    """
    pictures = _compile(letter, "svg", BLANK if signed else None)
    # Typst gives only several pages as a list.
    return pictures if isinstance(pictures, list) else [cast(bytes, pictures)]


# Typst can put a page of a PDF into a document, like any other picture.
_ONE_PAGE = b"""#set page(width: 210mm, height: 297mm, margin: 0mm)
#image(sys.inputs.file, page: int(sys.inputs.page), width: 100%)"""


def pdf_picture(pdf: Path, number: int) -> bytes | None:
    """A page of a finished PDF as a picture (SVG): exactly what is in the file.

    None if the PDF has no such page. Raises ``ExportError`` if it can't be read.
    """
    if number < 1:
        return None
    try:
        return _page(pdf, number)
    except typst.TypstError as exc:
        # Typst has no number of the pages. If the first one works, the file is fine.
        if number > 1 and pdf_picture(pdf, 1) is not None:
            return None
        raise ExportError(f"{pdf}: can't be shown: {exc}") from exc


def _page(pdf: Path, number: int) -> bytes:
    compiler = typst.Compiler(
        root=pdf.parent, sys_inputs={"file": pdf.name, "page": str(number)}
    )
    return cast(bytes, compiler.compile(_ONE_PAGE, format="svg"))


def count_pages(letter: WholeLetter) -> int:
    """How many pages the PDF needs with a signature. Raises ``ExportError``.

    Typst has no number for this, but it gives one picture for each page.
    """
    return len(letter_pictures(letter, signed=True))


def _compile(
    letter: WholeLetter, format: Literal["pdf", "svg"], signature: Path | None
) -> bytes | list[bytes] | None:
    """Lets Typst lay out the letter. Raises ``ExportError``."""
    # The font has no tab, so the words around it would stick together. clean() makes
    # it a space.
    paragraphs = re.split(r"\n\s*\n", clean_lines(letter.text).strip())
    data = {
        "contact": letter.contact.model_dump(),
        "recipient": [clean(line) for line in letter.recipient],
        "subject": [clean(line) for line in letter.subject],
        "date": f"{letter.day:%d.%m.%Y}",
        # A line break inside a paragraph stays, because you approved it like that.
        "paragraphs": [paragraph.splitlines() for paragraph in paragraphs],
        # Without a picture, the space above your name stays empty.
        "signature": None if signature is None else signature.name,
    }
    compiler = typst.Compiler(
        # Typst reads pictures only from this folder.
        root=None if signature is None else signature.parent,
        # Only our own font. With the fonts of the PC, the letter would look different
        # on each one.
        font_paths=typst.Fonts(
            include_system_fonts=False,
            include_embedded_fonts=False,
            font_paths=[FONTS],
        ),
        # As data, never as a part of the layout: Typst would run it as code.
        sys_inputs={"letter": json.dumps(data)},
    )
    try:
        return compiler.compile(LAYOUT.read_bytes(), format=format)
    except typst.TypstError as exc:
        if signature is None:
            raise ExportError(f"Typst can't make the PDF: {exc}") from exc
        # The same layout works without a picture, so the picture is the reason.
        raise ExportError(f"{signature}: can't be read as a PNG: {exc}") from exc
