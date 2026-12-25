"""Reads an exported letter, for the test files."""

from pathlib import Path

from pypdf import PdfReader


def pdf_text(file: Path) -> str:
    """All of its text, ``squeezed``."""
    return squeezed("".join(page.extract_text() for page in PdfReader(file).pages))


def squeezed(text: str) -> str:
    """Without spaces and line breaks, because the lines of a PDF end elsewhere."""
    return "".join(text.split())
