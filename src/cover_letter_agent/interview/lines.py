"""Compares the lines of a station: what your CV says about a job.

The same line often looks a little different. A PDF breaks a word at the end of a line
("Einarbei-tung"), and a model joins two points or adds a full stop. So only the letters
and digits count, and the few signs that change what a line says.

If it isn't sure that a line is the same, it is another one: you see what was left out,
but nobody would show you a wrong number.
"""

import re
from collections.abc import Iterable

from job_match_agent.text import normalize

# They count like letters: "C#" is not "C++", and "20 %" is not "20 €".
_SYMBOLS = "+#%€$£<>=≤≥~±"
_REST = rf"(?:(?![{_SYMBOLS}])[\W_])+"  # all that isn't a letter, a digit or a symbol
_PARTS = re.compile(rf"\d+|{_REST}|.")
# normalize() doesn't know these two. Some PDFs have a soft hyphen for each dash.
_MORE_DASHES = str.maketrans("\N{SOFT HYPHEN}\N{HORIZONTAL BAR}", "--")


class LineText:
    """A text in which you look for lines."""

    def __init__(self, text: str) -> None:
        self._words = _words(text)

    def has(self, line: str) -> bool:
        key = _key(line)
        if not any(char.isalnum() for char in key):
            return False
        pattern = " ?".join(map(re.escape, _PARTS.findall(key)))
        # Never a part of a word or of a number: "1.200 Kunden" are not "200 Kunden",
        # and neither "3,5" nor "3 %" is a "3".
        start = r"(?<!\w)(?<![^\w ])" if key[0].isdigit() else r"(?<!\w)"
        end = r"(?![^ ])" + (r"(?! [%€$£])" if key[-1].isdigit() else "")
        return re.search(start + pattern + end, self._words) is not None


def lines_key(lines: Iterable[str]) -> str:
    """Equal for the same lines, also if they are divided in another way."""
    return _key(" ".join(map(_key, lines)))


def _key(text: str) -> str:
    """Without any space, except between two numbers: "2020 3" is not "20203"."""
    return re.sub(r"(?<!\d) | (?!\d)", "", _words(text))


def _words(text: str) -> str:
    """Only letters, digits and symbols, with one space for all that is between them.

    Between two digits the sign stays, because "3,5" is not "35". The spaces around it
    only say that two numbers can stand there: "Vue 3, 2 Projekte". A dash has none, so
    "2021 – 2026" is "2021-2026". But at the start of a line it is a bullet.
    """
    rows = (normalize(row.translate(_MORE_DASHES)) for row in text.splitlines())
    plain = "\n".join(re.sub(" ?(?:- ?)+", "-", row) for row in rows)

    def shorter(rest: re.Match[str]) -> str:
        before, after = plain[: rest.start()][-1:], plain[rest.end() :][:1]
        if not (before.isdigit() and after.isdigit()):
            return " "
        sign = "".join(rest[0].split())
        if sign == rest[0]:
            return sign
        return f" {sign} " if sign else " "

    return re.sub(_REST, shorter, plain).strip()
