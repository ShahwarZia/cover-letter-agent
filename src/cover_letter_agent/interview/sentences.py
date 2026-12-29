"""Lets a model turn your answers of one topic into sentences for your letters."""

from collections.abc import Iterator, Sequence
from datetime import date
from pathlib import Path
from typing import NamedTuple

from job_match_agent.llm.chat import ChatModel, JsonObject
from job_match_agent.output import clean
from job_match_agent.profile import Profile
from job_match_agent.text import normalize
from pydantic import BaseModel

from cover_letter_agent.inputs.me import Facts, Place
from cover_letter_agent.interview.check import find_marks
from cover_letter_agent.interview.questions import (
    facts_of,
    same_employer,
    station_text,
    usable_questions,
)
from cover_letter_agent.interview.topics import Interview, Mark, Sentence, Topic
from cover_letter_agent.llm.ask import ask, list_schema, object_schema
from cover_letter_agent.writer.prompt import german_level, place_heading

MOST = 12  # sentences for one topic
MOST_FOLLOW_UPS = 2

_RULES = Path(__file__).parent / "facts.md"
_NO_MORE = "You have already asked back once, so ask nothing now."


class _DraftFact(BaseModel):
    text: str
    answers: list[int] = []
    place: str = ""


class _Draft(BaseModel):
    """As the model writes it. The code checks all of it."""

    facts: list[_DraftFact]
    questions: list[str] = []


class Context(NamedTuple):
    """What the model and the check need besides the topic itself."""

    interview: Interview
    profile: Profile
    facts: Facts


class Written(NamedTuple):
    sentences: tuple[Sentence, ...]
    follow_ups: tuple[str, ...]  # what the model still wants to know


async def write_sentences(
    chat: ChatModel, topic: Topic, context: Context, today: date
) -> Written:
    """One request. Raises ``ServiceError``."""
    # By the name that the model reads. So each employer is there only once.
    places = {place_heading(place): place for place in _places(topic, context)}
    # Without a station, each of your facts can say something about it already.
    station, texts = topic.station, context.facts.texts.values()
    facts = [*(facts_of(station, context.facts) if station else texts)]
    draft = await ask(
        chat,
        # Not format(): it would fail on any other brace in the rules.
        _RULES.read_text(encoding="utf-8")
        .replace("{level}", german_level(context.profile.languages))
        .replace("{follow_up}", _NO_MORE if topic.asked_back else ""),
        _prompt(topic, facts, [*places]),
        _schema([*places]),
        _Draft,
    )

    said = [*_said(topic)]
    old = {normalize(fact) for fact in facts}
    sentences: dict[str, Sentence] = {}
    for fact in draft.facts:
        text = " ".join(clean(fact.text).split())
        if not text or normalize(text) in old:
            continue
        # If the model names another place, the last one counts: the only one, or the
        # one that is no real place.
        place = places.get(fact.place) or [*places.values()][-1]
        numbers = _answered(topic, fact.answers)
        marks = find_marks(text, said, station, place, context.profile, today)
        if not numbers and station is None:
            # There is no line of your CV that it could come from.
            marks = (*marks, Mark(reason="the model doesn't say which answer it uses"))
        sentence = Sentence(text=text, questions=numbers, place=place, marks=marks)
        sentences.setdefault(normalize(text), sentence)
    follow_ups = () if topic.asked_back else _follow_ups(topic, draft.questions, facts)
    return Written(tuple(sentences.values())[:MOST], follow_ups)


def _places(topic: Topic, context: Context) -> Iterator[Place]:
    """Where the sentences of this topic can belong."""
    employers = [place for place in context.facts.places.values() if place.employer]

    def employer(name: str) -> Place:
        """As your facts write it. With another name it would get a table of its own in
        your me.toml."""
        same = (place for place in employers if same_employer(place.employer, name))
        return next(same, Place(kind="work", employer=name))

    if topic.station:
        kind = topic.station.kind
        is_work = kind == "work"
        yield employer(topic.station.employer) if is_work else Place(kind=kind)
        return
    if topic.kind == "skills":
        yield from employers
        for other in context.interview.topics:
            if other.station and other.station.kind == "work":
                yield employer(other.station.employer)
    if topic.kind != "about_me":
        yield Place(kind="own_project")
        yield Place(kind="education")
    yield Place(kind="about_me")


def _said(topic: Topic) -> Iterator[str]:
    """What counts as said by you in this topic, besides the lines of your CV."""
    for question in topic.questions:
        if question.answer:
            yield question.answer
            if topic.kind == "skills":
                # They come from your profile, and nobody repeats them in the answer.
                yield question.text
    # Not the time of a gap: you haven't said that you did one thing in all of it. So
    # "Von 04/2020 bis 02/2021 habe ich einen Kurs gemacht" gets a mark.


def _answered(topic: Topic, numbers: Sequence[int]) -> tuple[int, ...]:
    """The model can name a question that isn't there or that has no answer."""
    answered = {
        number
        for number, question in enumerate(topic.questions, start=1)
        if question.answer
    }
    return tuple(sorted(answered.intersection(numbers)))


def _follow_ups(
    topic: Topic, questions: Sequence[str], facts: Sequence[str]
) -> tuple[str, ...]:
    asked = {normalize(question.text) for question in topic.questions}
    new = [question for question in questions if normalize(question) not in asked]
    cv = [station_text(topic.station)] if topic.station else []
    # A question may name the time of the gap, like the first one does.
    gap = [topic.gap.time] if topic.gap else []
    return usable_questions(new, [*_said(topic), *facts, *cv, *gap], MOST_FOLLOW_UPS)


def _prompt(topic: Topic, facts: Sequence[str], places: Sequence[str]) -> str:
    if topic.station:
        cv = station_text(topic.station)
    elif topic.gap:
        cv = f"Nothing for this time: {topic.gap.time}"
    else:
        cv = "Nothing about this topic."
    listed_facts = "\n".join(f"- {fact}" for fact in facts)
    listed_places = "\n".join(f"- {place}" for place in places)
    answers = (
        f'<question number="{number}">\n{question.text}\n'
        f"The person's answer: {question.answer}\n</question>"
        for number, question in enumerate(topic.questions, start=1)
        if question.answer
    )
    return "\n\n".join(
        [
            f"<cv>\n{cv}\n</cv>",
            f"<known_facts>\n{listed_facts or 'None yet.'}\n</known_facts>",
            *answers,
            f"<places>\n{listed_places}\n</places>",
        ]
    )


def _schema(places: Sequence[str]) -> JsonObject:
    text: JsonObject = {"type": "string"}
    fact = object_schema(
        text=text,
        answers={"type": "array", "items": {"type": "integer"}},
        place={"type": "string", "enum": [*places]},
    )
    return object_schema(
        facts=list_schema(fact, most=MOST),
        questions=list_schema(text, most=MOST_FOLLOW_UPS),
    )
