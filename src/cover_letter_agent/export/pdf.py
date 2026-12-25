"""The PDF of an approved letter.

Typst makes it, a program that turns a layout and some data into a document. The
layout is ``letter.typ``. The package ``typst`` holds the whole program, so there is
nothing else to install.
"""

import json
import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import cast

import typst
from job_match_agent.output import clean

from cover_letter_agent.inputs.me import Contact
from cover_letter_agent.text import clean_lines

LAYOUT = Path(__file__).with_name("letter.typ")
FONTS = Path(__file__).with_name("fonts")


class ExportError(Exception):
    """The file can't be made or written.

    Not a plain ``OSError``, because a writer can raise one too (``TimeoutError``
    is one), and there it is a bug.
    """


def pdf_name(name: str) -> str:
    """The company sees it. So it has your name in it and not the ID of the run."""
    return f"Anschreiben_{re.sub(r'[^\w-]+', '_', name).strip('_')}.pdf"


def letter_pdf(
    contact: Contact,
    recipient: Sequence[str],
    subject: Sequence[str],
    text: str,
    day: date,
) -> bytes:
    """Raises ``ExportError``."""
    # The font has no tab, so the words around it would stick together. clean() makes
    # it a space.
    paragraphs = re.split(r"\n\s*\n", clean_lines(text).strip())
    letter = {
        "contact": contact.model_dump(),
        "recipient": [clean(line) for line in recipient],
        "subject": [clean(line) for line in subject],
        "date": f"{day:%d.%m.%Y}",
        # A line break inside a paragraph stays, because you approved it like that.
        "paragraphs": [paragraph.splitlines() for paragraph in paragraphs],
        "signature": None,  # the space above your name stays empty
    }
    compiler = typst.Compiler(
        # Only our own font. With the fonts of the PC, the letter would look different
        # on each one.
        font_paths=typst.Fonts(
            include_system_fonts=False,
            include_embedded_fonts=False,
            font_paths=[FONTS],
        ),
        # As data, never as a part of the layout: Typst would run it as code.
        sys_inputs={"letter": json.dumps(letter)},
    )
    try:
        pdf = compiler.compile(LAYOUT.read_bytes())
    except typst.TypstError as exc:
        raise ExportError(f"Typst can't make the PDF: {exc}") from exc
    # A list comes only from pictures of several pages, and None only if Typst writes
    # the file itself.
    return cast(bytes, pdf)
