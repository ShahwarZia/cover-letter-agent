"""Degrees: which ones a sentence says that you have, and whether a fact shows one."""

import re
from collections.abc import Iterator

# "Master", "Masterabschluss", but not "Masterarbeit" and not "Scrum Master"
_DEGREE = re.compile(
    r"(?<!Scrum )\b(?:(Bachelor|Master|Diplom)(?:abschluss|titel|grad)?|Promotion)\b"
)
# A sign that you aren't finished counts only in the same part of the sentence. In
# "Ich habe einen Master und mache gern Sport" it is about something else.
_PART = re.compile(r",|\b(?:und|aber)\b")
# Only in a fact. In a letter these words can be about something else: "Mit meinem
# Master suche ich derzeit eine Stelle".
_NOW = re.compile(
    r"\b(?:zurzeit|zur zeit|derzeit|gerade|aktuell|momentan|im moment)\b",
    re.IGNORECASE,
)


def claimed_degrees(sentence: str) -> Iterator[str]:
    """As they stand in it. Not those that it says you haven't finished."""
    for part in _PART.split(sentence):
        for found in _DEGREE.finditer(part):
            if not _is_unfinished(part, _name(found)):
                yield found.group()


def shows_degree(fact: str, degree: str) -> bool:
    """You have it. "Derzeit Master in Informatik" doesn't show that."""
    wanted = _DEGREE.search(degree)
    return wanted is not None and any(
        _name(found) == _name(wanted)
        and not _NOW.search(part)
        and not _is_unfinished(part, _name(found))
        for part in _PART.split(fact)
        for found in _DEGREE.finditer(part)
    )


def _name(found: re.Match[str]) -> str:
    """ "Master" for "Masterabschluss"."""
    return found[1] or found.group()


def _is_unfinished(part: str, degree: str) -> bool:
    """The sign has to belong to the degree."""
    start = r"\b(?:mache|studiere|absolviere|beginne)\b"
    signs = (
        rf"\bim {degree}\b",
        rf"\bneben (?:dem|meinem) {degree}\b",
        rf"{start}(?:(?!\bmit\b).)*\b{degree}",  # "mache gerade meinen Master"
        rf"\b(?:meinen|den) {degree}.*{start}",  # "meinen Master mache ich"
        r"\bschlie(?:ß|ss)e\b.*\bab\b",
        r"\b(?:werde|will|möchte)\b.*\babschlie(?:ß|ss)en\b",
    )
    return re.search("|".join(signs), part, re.IGNORECASE) is not None
