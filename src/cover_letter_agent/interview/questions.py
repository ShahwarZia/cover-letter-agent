"""Lets a model write the questions about your stations: one request for all of them."""

import re
from collections.abc import Iterable, Sequence
from pathlib import Path

from job_match_agent.llm.chat import ChatModel, JsonObject
from job_match_agent.output import clean
from job_match_agent.text import normalize
from pydantic import BaseModel

from cover_letter_agent.claims.names import short_name
from cover_letter_agent.inputs.me import Facts, Place
from cover_letter_agent.interview.career import Station
from cover_letter_agent.llm.ask import ask, list_schema, object_schema
from cover_letter_agent.writer.prompt import place_heading

MOST = 3  # questions for each station
MAX_QUESTION = 300  # characters

_RULES = Path(__file__).parent / "questions.md"


class _ForStation(BaseModel):
    station: int
    questions: list[str]


class _Answer(BaseModel):
    """As the model writes it. The code checks the numbers and the questions."""

    stations: list[_ForStation]


async def ask_questions(
    chat: ChatModel, stations: Sequence[Station], facts: Facts
) -> dict[Station, tuple[str, ...]]:
    """One request. A station can get no question, if your facts already say enough.

    Raises ``ServiceError``.
    """
    rules = _RULES.read_text(encoding="utf-8")
    answer = await ask(chat, rules, _prompt(stations, facts), _schema(), _Answer)
    written: dict[int, list[str]] = {}
    for part in answer.stations:
        written.setdefault(part.station, []).extend(part.questions)
    return {
        station: usable_questions(
            written.get(number, []),
            [station_text(station), *facts_of(station, facts)],
            MOST,
        )
        for number, station in enumerate(stations, start=1)
    }


def usable_questions(
    questions: Iterable[str], known: Iterable[str], most: int
) -> tuple[str, ...]:
    """A number that you haven't said would put an answer into your mouth."""
    numbers = {number for text in known for number in _numbers(text)}
    found: dict[str, str] = {}
    for question in questions:
        text = " ".join(clean(question).split())
        if text and len(text) <= MAX_QUESTION and _numbers(text) <= numbers:
            found.setdefault(normalize(text), text)
    return tuple(found.values())[:most]


def station_text(station: Station) -> str:
    """As the model reads it."""
    head = filter(None, (station.title, station.place, station.time))
    return "\n".join([*head, *(f"- {line}" for line in station.lines)])


def facts_of(station: Station, facts: Facts) -> dict[str, Place]:
    """For a job the facts of this employer, by their text.

    A fact doesn't say to which project or degree it belongs, so these get all of them.
    """
    found = ((text, facts.places[fact_id]) for fact_id, text in facts.texts.items())
    return {
        text: place
        for text, place in found
        if place.kind == station.kind
        and (place.kind != "work" or same_employer(place.employer, station.employer))
    }


def same_employer(name: str, other: str) -> bool:
    """Also if only one of them has the legal form or the city."""
    return normalize(short_name(name)) == normalize(short_name(other))


def _numbers(text: str) -> set[str]:
    """Without the point of "1.000" and the zero of "03/2021"."""
    plain = re.sub(r"(?<=\d)[.,](?=\d{3}(?!\d))", "", text)
    return {number.lstrip("0") for number in re.findall(r"\d+", plain)}


def _prompt(stations: Sequence[Station], facts: Facts) -> str:
    parts = [
        f'<station number="{number}">\n{station_text(station)}\n</station>'
        for number, station in enumerate(stations, start=1)
    ]
    # Each fact once, also if two stations are at the same employer.
    known = {
        text: place
        for station in stations
        for text, place in facts_of(station, facts).items()
    }
    by_place: dict[str, list[str]] = {}
    for text, place in known.items():
        by_place.setdefault(place_heading(place), []).append(f"- {text}")
    groups = ("\n".join([f"{name}:", *some]) for name, some in by_place.items())
    listed = "\n\n".join(groups) or "No facts are known yet."
    return "\n\n".join([*parts, f"<facts>\n{listed}\n</facts>"])


def _schema() -> JsonObject:
    text: JsonObject = {"type": "string"}
    station = object_schema(
        station={"type": "integer"}, questions=list_schema(text, least=1, most=MOST)
    )
    return object_schema(stations={"type": "array", "items": station})
