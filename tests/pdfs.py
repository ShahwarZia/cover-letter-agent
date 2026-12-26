"""Reads an exported letter, and has two pictures for a signature."""

from pathlib import Path

from pypdf import PdfReader

# One dark pixel each.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108000000003a7e9b55"
    "0000000a4944415478da63500000002200214e671d860000000049454e44ae426082"
)
JPG = (
    bytes.fromhex("ffd8ffe000104a46494600010100000100010000ffdb004300")
    + b"\xff" * 64
    + bytes.fromhex(
        "ffc0000b080001000101011100ffc40014000100000000000000000000000000000003"
        "ffc40014100100000000000000000000000000000000ffda0008010100003f0037ffd9"
    )
)


def pdf_text(file: Path) -> str:
    """All of its text, ``squeezed``."""
    return squeezed("".join(page.extract_text() for page in PdfReader(file).pages))


def squeezed(text: str) -> str:
    """Without spaces and line breaks, because the lines of a PDF end elsewhere."""
    return "".join(text.split())


def count_pictures(file: Path) -> int:
    return sum(len(page.images) for page in PdfReader(file).pages)
