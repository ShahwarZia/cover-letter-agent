"""Makes the topics of the interview from your career, your skills and your facts.

After a new CV it only adds what is new. What you have typed always stays.
"""

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from datetime import date
from itertools import batched
from pathlib import Path
from typing import NamedTuple

from job_match_agent.llm.chat import ChatModel
from job_match_agent.text import normalize

from cover_letter_agent.claims.technologies import shows
from cover_letter_agent.inputs.me import Facts
from cover_letter_agent.interview.career import Career, Station, same_station
from cover_letter_agent.interview.questions import (
    ask_questions,
    facts_of,
    station_text,
)
from cover_letter_agent.interview.times import (
    Months,
    gaps,
    read_time,
    say_month,
    start_year,
)
from cover_letter_agent.interview.topics import (
    Gap,
    Interview,
    Question,
    Topic,
    load_interview,
    save_interview,
)

SKILLS = 5  # in one question
_ABOUT_ME = (
    "Introduce yourself in two or three sentences.",
    "What kind of work do you like most, and why?",
    "How do you work? Tell one example.",
)
# If the model has no question for a station that no fact is about.
_WITHOUT_MODEL = {
    "work": "What did you do there, and what came out of it?",
    "own_project": "What is it for, and what did you build yourself?",
    "education": "What did you learn there that helps you at work?",
}

# By station: the questions that the model has written now.
type _Asked = Mapping[Station, Sequence[str]]


class Known(NamedTuple):
    """What the questions come from."""

    career: Career
    skills: Sequence[str]
    facts: Facts


async def prepare(
    pick_reader: Callable[[], ChatModel], known: Known, file: Path, today: date
) -> Interview:
    """At most one request, and none if no station is new.

    Raises ``ServiceError``, ``SettingsError`` or ``NotSavedError``. Then nothing has
    changed.
    """
    parts = _open_parts(known.career, load_interview(file))
    asked: _Asked = {}
    if parts:
        answer = await ask_questions(pick_reader(), [*parts.values()], known.facts)
        asked = {station: answer[part] for station, part in parts.items()}
    # Read again: you can have typed an answer while the model was writing.
    interview = _merge(load_interview(file), known, asked, today)
    save_interview(interview, file)
    return interview


def _open_parts(career: Career, old: Interview) -> dict[Station, Station]:
    """The stations that need questions, and for each one what to ask about.

    If you have already answered something there, or if you are done with it, that is
    only its new lines.
    """
    topics = _topics_of(career, old)
    parts: dict[Station, Station] = {}
    for station in career.stations:
        topic = topics.get(station)
        before = _lines(topic.station) if topic and topic.station else None
        if before == _lines(station):
            continue
        if topic is None or before is None or not topic.is_begun:
            parts[station] = station
            continue
        new = tuple(line for line in station.lines if normalize(line) not in before)
        if new:
            parts[station] = station.model_copy(update={"lines": new})
    return parts


def _lines(station: Station) -> str:
    """As one text, because a model divides the same text in another way."""
    return normalize(" ".join(station.lines))


def _topics_of(career: Career, old: Interview) -> dict[Station, Topic]:
    """The topic that each station already has. Not one topic for two stations."""
    rest = [(topic, topic.station) for topic in old.topics if topic.station]
    found: dict[Station, Topic] = {}
    # First the stations without a change. Two with the same title and year are only
    # told apart by the rest.
    keys: tuple[Callable[[Station], object], ...] = (station_text, same_station)
    for key in keys:
        for station in career.stations:
            same = [pair for pair in rest if key(pair[1]) == key(station)]
            if same and station not in found:
                found[station] = same[0][0]
                rest.remove(same[0])
    return found


def _merge(old: Interview, known: Known, asked: _Asked, today: date) -> Interview:
    dated = [
        *_station_topics(old, known, asked),
        *_gap_topics(old, known.career, today),
    ]
    used = {topic.id for topic in dated}
    # Their station or gap is gone, but not what you have written about it.
    dated += (
        topic
        for topic in old.topics
        if topic.kind in ("station", "gap") and topic.is_answered
        if topic.id not in used
    )
    dated.sort(key=lambda topic: _when(topic, today), reverse=True)
    about_me = [topic for topic in old.topics if topic.kind == "about_me"] or [
        Topic(kind="about_me", questions=_questions(_ABOUT_ME))
    ]
    return Interview(topics=(*about_me, *dated, *_skill_topics(old, known)))


def _station_topics(old: Interview, known: Known, asked: _Asked) -> Iterator[Topic]:
    topics = _topics_of(known.career, old)
    # dict.fromkeys: a career that you have changed can have the same station twice.
    for station in dict.fromkeys(known.career.stations):
        topic = topics.get(station) or Topic(kind="station")
        if station in asked:
            new = _questions(asked[station])
            if topic.is_begun:
                topic = topic.with_more(new)
            else:
                if not new and not facts_of(station, known.facts):
                    new = _questions([_WITHOUT_MODEL[station.kind]])
                topic = topic.model_copy(update={"questions": new})
        yield topic.model_copy(update={"station": station})


def _gap_topics(old: Interview, career: Career, today: date) -> Iterator[Topic]:
    times = [read_time(station.time, today) for station in career.stations]
    by_start = {topic.gap.start: topic for topic in old.topics if topic.gap}
    for months in gaps([time for time in times if time], today):
        start, end = map(say_month, months[:2])
        if months.runs:
            gap = Gap(start=start)
            question = f"What have you done since {start}?"
        else:
            gap = Gap(start=start, end=end)
            question = f"What did you do between {start} and {end}?"
        topic = by_start.get(start) or Topic(kind="gap")
        # An open gap can have an end now, so its question changes too.
        questions = topic.questions if topic.is_begun else _questions([question])
        yield topic.model_copy(update={"gap": gap, "questions": questions})


def _skill_topics(old: Interview, known: Known) -> Iterator[Topic]:
    """One topic for all skills that nothing shows. A letter can't use them yet."""
    topics = [topic for topic in old.topics if topic.kind == "skills"]
    topic = topics[0] if topics else Topic(kind="skills")
    # Once the topic is done, nobody asks for the same skills again.
    kept = tuple(q for q in topic.questions if q.answer or topic.is_done)
    texts = [
        *map(station_text, known.career.stations),
        *known.facts.texts.values(),
        *(question.text for question in kept),
    ]
    skills = [s for s in known.skills if not any(shows(text, s) for text in texts)]
    new = _questions(
        f"Where did you use {_listed(some)}?"
        for some in batched(skills, SKILLS, strict=False)
    )
    if kept or new:
        yield topic.model_copy(update={"questions": kept}).with_more(new)


def _when(topic: Topic, today: date) -> tuple[int, int]:
    """For the order. One without a time comes last."""
    dated = topic.gap or topic.station
    text = dated.time if dated else ""
    months = read_time(text, today)
    if months is None:
        year = start_year(text) or 0  # "2020" for a degree
        months = Months(year * 12, year * 12 + 11)
    return months.last, months.first


def _questions(texts: Iterable[str]) -> tuple[Question, ...]:
    return tuple(Question(text=text) for text in texts)


def _listed(names: Sequence[str]) -> str:
    *most, last = names
    return f"{', '.join(most)} and {last}" if most else last
