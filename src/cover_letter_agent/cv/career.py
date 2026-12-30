"""Reads your career from the text of your CV.

A model finds the stations, but it may only copy. The code drops each value that doesn't
stand in the CV, as job-match-agent does it for the profile.
"""

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, NamedTuple

from job_match_agent.llm.chat import ChatModel, JsonObject
from job_match_agent.output import clean
from job_match_agent.profile import CvText, Dropped
from job_match_agent.text import normalize
from pydantic import BaseModel, BeforeValidator

from cover_letter_agent.interview.career import (
    MAX_LINE,
    MAX_LINES,
    MAX_NAME,
    MAX_STATIONS,
    MAX_TIME,
    Career,
    Station,
    StationKind,
)
from cover_letter_agent.interview.lines import LineText
from cover_letter_agent.llm.ask import ask, list_schema, object_schema

RULES = Path(__file__).parent / "career.md"  # the demo knows this request by them
# In front of a line. Word writes the bullet of a sub-point as the letter "o".
_BULLET = re.compile(r"^(?:[-–—•·▪▫●○◦‣*\s]|o\s)+")
_LETTER_BULLET = re.compile(r"^\s*o\s", re.MULTILINE)
_CONTACT_MARKS = ("@", "://", "www.")  # the same as in the profile


def _text(value: object) -> object:
    """Some models write null for a value that the CV doesn't have."""
    return "" if value is None else value


type _Text = Annotated[str, BeforeValidator(_text)]


class _DraftStation(BaseModel):
    kind: StationKind
    title: _Text = ""
    place: _Text = ""
    time: _Text = ""
    lines: list[str] = []


class _DraftCareer(BaseModel):
    """As the model writes it. The code checks the values and their limits."""

    stations: list[_DraftStation]


class FoundCareer(NamedTuple):
    career: Career
    dropped: tuple[Dropped, ...]


async def extract_career(chat: ChatModel, cv_text: str) -> FoundCareer:
    """One request. Raises ``ServiceError``."""
    rules = RULES.read_text(encoding="utf-8")
    text = f"<cv>\n{cv_text}\n</cv>"
    draft = await ask(chat, rules, text, _schema(), _DraftCareer)
    return _Check(cv_text).career(draft.stations)


def shows(cv_text: str, station: Station) -> bool:
    """The CV has it, whatever the model says. Its lines don't count: you can have
    written them yourself."""
    cv = CvText(_plain(cv_text))
    return all(
        cv.contains(_plain(value)) for value in (station.title, station.time) if value
    )


def _schema() -> JsonObject:
    text: JsonObject = {"type": "string"}
    kinds: JsonObject = {
        "type": "string",
        "enum": ["work", "own_project", "education"],
    }
    station = object_schema(
        kind=kinds,
        title=text,
        place=text,
        time=text,
        lines=list_schema(text, most=MAX_LINES),
    )
    return object_schema(stations=list_schema(station, most=MAX_STATIONS))


class _Check:
    """Keeps only what stands in the CV, and remembers the rest in ``dropped``."""

    def __init__(self, cv_text: str) -> None:
        self._cv = CvText(_plain(cv_text))
        # Also without the "o" bullets: the model can copy them, or join the points.
        texts = (cv_text, _LETTER_BULLET.sub("", cv_text))
        self._line_texts = [*map(LineText, texts)]
        self._dropped: list[Dropped] = []

    def career(self, drafts: Sequence[_DraftStation]) -> FoundCareer:
        stations: list[Station] = []
        for draft in drafts:
            # Without a title there is nothing to ask about.
            title = self._value("title", draft.title, MAX_NAME)
            if not title:
                continue
            station = Station(
                kind=draft.kind,
                title=title,
                place=self._value("place", draft.place, MAX_NAME, may_miss=True),
                time=self._value("time", draft.time, MAX_TIME, may_miss=True),
                lines=self._lines(draft.lines),
            )
            if station in stations:
                self._drop("station", None, "repeated")
            elif len(stations) == MAX_STATIONS:
                self._drop("station", None, f"more than {MAX_STATIONS}")
            else:
                stations.append(station)
        return FoundCareer(Career(stations=tuple(stations)), tuple(self._dropped))

    def _lines(self, lines: Sequence[str]) -> tuple[str, ...]:
        values = (self._value("lines", _BULLET.sub("", x), MAX_LINE) for x in lines)
        found = [*dict.fromkeys(filter(None, values))]
        if len(found) > MAX_LINES:
            self._drop("lines", None, f"more than {MAX_LINES}")
        return tuple(found[:MAX_LINES])

    def _value(
        self, field: str, text: str, max_chars: int, *, may_miss: bool = False
    ) -> str:
        """In one line. Empty if it can't be used."""
        value = " ".join(clean(text).split())
        if not value:
            if not may_miss:
                self._drop(field, None, "empty")
        elif any(mark in value.casefold() for mark in _CONTACT_MARKS):
            self._drop(field, None, "looks like contact details")
        elif len(value) > max_chars:
            self._drop(field, None, f"longer than {max_chars} characters")
        elif not self._shows(field, value):
            self._drop(field, value, "not in the CV")
        else:
            return value
        return ""

    def _shows(self, field: str, value: str) -> bool:
        """A line may look a little different. A title, a place and a time may not."""
        if field == "lines":
            return any(text.has(value) for text in self._line_texts)
        return self._cv.contains(_plain(value))

    def _drop(self, field: str, value: str | None, reason: str) -> None:
        self._dropped.append(Dropped(field=field, value=value, reason=reason))


def _plain(text: str) -> str:
    """Without the spaces around a dash. "03/2021–06/2026" and "03/2021 – 06/2026" are
    the same time, and without it the code couldn't find the gaps."""
    return re.sub(r"\s*-\s*", "-", normalize(text))
