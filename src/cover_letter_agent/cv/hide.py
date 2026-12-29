"""Hides your contact details in the text of a CV, before a model gets it.

No code finds all of them. So the page shows you the whole text first, and you hide the
rest yourself or bring a part back.
"""

import re
import unicodedata
from collections.abc import Iterator
from datetime import date
from difflib import SequenceMatcher

from pydantic import BaseModel


class Piece(BaseModel):
    """A part of the text.

    Not its position: Python counts an emoji as one character, a browser as two. So the
    page would hide the wrong letters.
    """

    text: str
    hidden: bool


# What has a form of its own, whatever the CV looks like.
_EMAIL = r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
_LINK = r"(?i:https?://|www\.)\S+|\b(?i:linkedin|github|gitlab|xing)\.com/\S+"
# + or 0 and at least seven more digits. After a zero and one digit, "/", "-" or "."
# means a month: "01/2019-03/2021" is the time of a job. The "+" in front of it is for
# "C++11/14/17/20".
_PHONE = (
    r"(?<![\w.+])(?!0\d[/.-])(?<!\d{4}[/-])"
    r"(?:\+\d|\(?0\d)(?:[ ()/.-]{0,3}\d){6,}(?!\w)"
)
# With its number. "Engineering 2021", "Monitoring 24/7" and "Spring 5" are no streets.
_STREET = (
    r"\b(?:[A-ZÄÖÜ][\w.-]*[ ])?[\w.-]*"
    r"(?i:str(?:aße|asse|\.)|weg|platz|allee|gasse|damm|ufer"
    r"|(?<![eo])(?<!\bsp)(?<!\bst)ring)"
    r"\s?\d{1,3}(?:\s?[a-z])?(?![\w/])"
)
# With what follows, up to the end of the address. Not "10000 Nutzer", because no postal
# code ends with 000, and not "ISO 27001 Audit".
_POSTAL_CODE = r"(?<!ISO )\b(?:D-)?(?!\d\d000)\d{5}[ ][A-ZÄÖÜ][^\n|,;•·]{1,40}"
# These two hide the whole line.
_PERSONAL = (
    r"(?im:^\W*(?:geburts\w+|geb\.|geboren|staatsangehörigkeit|nationalität"
    r"|familienstand|konfession|date of birth|place of birth|nationality"
    r"|marital status)\b.*$)"
)
# Only with a colon, because "Telefon- und E-Mail-Support" is a job.
_LABEL = (
    r"(?im:^\W*(?:alter|kinder|adresse|anschrift|wohnort|telefon|tel\.?|mobil|handy"
    r"|address|phone|age)\s*:.*$)"
)
_FORMS = [
    re.compile(form)
    for form in (_EMAIL, _LINK, _PHONE, _STREET, _POSTAL_CODE, _PERSONAL, _LABEL)
]

_DATE = re.compile(r"(?<![\d.])\d{1,2}\.\s?(?:\d{1,2}\.|[A-Z][a-zä]+)\s?(\d{4})(?!\d)")
_TIME_BEFORE = re.compile(r"(?i)(?:[–—-]|\b(?:bis|seit|ab|von|since|from|to))\s*$")
_TIME_AFTER = re.compile(r"(?i)\s*(?:[–—-]|bis\b|to\b)")
_BIRTHDAY_AGE = 14  # years. Nobody who writes a CV is younger.

_WORD = re.compile(r"[^\W\d_]{2,}")
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue"})
# Parts of a name that are also usual words. Hiding "von" would tear holes into every
# sentence, and it doesn't say who you are.
_SMALL_WORDS = frozenset(
    "von vom van der den dem de zu zum zur und ten ter di da del bin".split()
)


def hide(cv: str, name: str, today: date) -> list[Piece]:
    """The whole text in pieces. Together they are exactly ``cv``."""
    pieces: list[Piece] = []
    end = 0
    for start, next_end in _merged(sorted(_found(cv, name, today))):
        pieces.append(Piece(text=cv[end:start], hidden=False))
        pieces.append(Piece(text=cv[start:next_end], hidden=True))
        end = next_end
    pieces.append(Piece(text=cv[end:], hidden=False))
    return [piece for piece in pieces if piece.text]


def _found(cv: str, name: str, today: date) -> Iterator[tuple[int, int]]:
    """Where each part to hide starts and ends. They can overlap."""
    for form in _FORMS:
        yield from (match.span() for match in form.finditer(cv))
    yield from _names(cv, name)
    yield from _birthdays(cv, today)


def _names(cv: str, name: str) -> Iterator[tuple[int, int]]:
    # Some keyboards write "ü" as two characters. The text of the CV has only one.
    words = _WORD.findall(unicodedata.normalize("NFKC", name))
    parts = [word for word in words if word.casefold() not in _SMALL_WORDS]
    for word in _WORD.finditer(cv):
        if any(_alike(word.group(), part) for part in parts):
            yield word.span()


def _alike(word: str, part: str) -> bool:
    """Also with a typing mistake. A short name must be the same, or "Wei" hides "zwei".

    "Müller" and "Mueller" are always the same.
    """
    one, other = (text.casefold().translate(_UMLAUTS) for text in (word, part))
    if one == other:
        return True
    return (
        min(len(word), len(part)) >= 5
        and SequenceMatcher(None, one, other).ratio() >= 0.8
    )


def _birthdays(cv: str, today: date) -> Iterator[tuple[int, int]]:
    """A single date of long ago is most likely your birthday."""
    for found in _DATE.finditer(cv):
        in_a_time = _TIME_BEFORE.search(cv[: found.start()]) or _TIME_AFTER.match(
            cv, found.end()
        )
        if not in_a_time and today.year - int(found[1]) >= _BIRTHDAY_AGE:
            yield found.span()


def _merged(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Makes one of those that overlap or touch. They must be sorted."""
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged
