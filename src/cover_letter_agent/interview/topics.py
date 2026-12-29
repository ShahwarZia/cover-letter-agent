"""The interview as it is saved: its topics, their questions, and your answers."""

import secrets
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from cover_letter_agent.files import read_or_put_aside, write_json
from cover_letter_agent.inputs.me import Place
from cover_letter_agent.interview.career import Station

type TopicKind = Literal["about_me", "station", "gap", "skills"]
# "done": you have approved its sentences, or said that none of them is a fact.
type TopicState = Literal["open", "done", "skipped"]


# In all of these, a new field needs a default, and none is renamed: they are saved.
class _Saved(BaseModel):
    model_config = ConfigDict(frozen=True)


class Question(_Saved):
    text: str
    answer: str = ""  # as you have typed it
    follow_up: bool = False  # the model has asked back, so it can quote your answer


class Gap(_Saved):
    """A time in which your CV says nothing."""

    start: str  # "04/2020"
    end: str | None = None  # None: until today

    @property
    def time(self) -> str:
        """In German, as the check and ``read_time`` know it."""
        return f"von {self.start} bis {self.end}" if self.end else f"seit {self.start}"


class Mark(_Saved):
    """Something in a sentence that you haven't said."""

    words: str = ""  # as they stand in it. Empty if it is about the whole sentence
    reason: str


class Sentence(_Saved):
    """Written by the model from your answers. It is no fact yet."""

    text: str
    # The numbers of the questions whose answers it comes from. The first one is 1.
    # Empty if it only says what stands in your CV.
    questions: tuple[int, ...] = ()
    place: Place
    marks: tuple[Mark, ...] = ()


class Topic(_Saved):
    # By chance, so that no website can guess it. A title in a URL would also stand in
    # the terminal.
    id: str = Field(default_factory=lambda: secrets.token_hex(8))
    kind: TopicKind
    station: Station | None = None  # only for the kind "station"
    gap: Gap | None = None  # only for the kind "gap"
    # Empty if your facts already say all that is interesting there.
    questions: tuple[Question, ...] = ()
    sentences: tuple[Sentence, ...] = ()
    asked_back: bool = False  # the model may do this once
    state: TopicState = "open"

    @property
    def is_answered(self) -> bool:
        """At least one question."""
        return any(question.answer for question in self.questions)

    @property
    def is_done(self) -> bool:
        return self.state == "done"

    @property
    def is_begun(self) -> bool:
        """You have typed something, or you are done with it. So a new CV must not ask
        all of it again."""
        return self.is_answered or self.is_done

    def with_more(self, new: Sequence[Question]) -> Topic:
        """After a new CV. A topic that is done opens again, only with what is new."""
        if not self.is_done:
            return self.model_copy(update={"questions": (*self.questions, *new)})
        if not new:
            return self
        return self.model_copy(update={"questions": tuple(new), "state": "open"})


class Interview(_Saved):
    topics: tuple[Topic, ...] = ()

    def topic(self, topic_id: str) -> Topic:
        """Raises ``UnknownTopicError``."""
        for topic in self.topics:
            if topic.id == topic_id:
                return topic
        raise UnknownTopicError

    def replace(self, new: Topic) -> Interview:
        return Interview(
            topics=tuple(new if t.id == new.id else t for t in self.topics)
        )


class UnknownTopicError(Exception):
    """There is no such topic. A new CV can have taken it away."""


def load_interview(file: Path) -> Interview:
    """Empty if there is none yet. A damaged file counts as none and is kept."""
    hint = "so prepare the interview again. Your answers are still in that file"
    return read_or_put_aside(file, Interview, hint) or Interview()


def save_interview(interview: Interview, file: Path) -> None:
    """Raises ``NotSavedError``."""
    write_json(file, interview, "your interview")
