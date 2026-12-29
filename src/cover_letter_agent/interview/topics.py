"""The interview as it is saved: its topics, their questions, and your answers."""

import secrets
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from cover_letter_agent.files import read_or_put_aside, write_json
from cover_letter_agent.interview.career import Station

type TopicKind = Literal["about_me", "station", "gap", "skills"]


# In all four, a new field needs a default, and none is renamed: they are saved.
class _Saved(BaseModel):
    model_config = ConfigDict(frozen=True)


class Question(_Saved):
    text: str
    answer: str = ""  # as you have typed it


class Gap(_Saved):
    """A time in which your CV says nothing."""

    start: str  # "04/2020"
    end: str | None = None  # None: until today


class Topic(_Saved):
    # By chance, so that no website can guess it. A title in a URL would also stand in
    # the terminal.
    id: str = Field(default_factory=lambda: secrets.token_hex(8))
    kind: TopicKind
    station: Station | None = None  # only for the kind "station"
    gap: Gap | None = None  # only for the kind "gap"
    # Empty if your facts already say all that is interesting there.
    questions: tuple[Question, ...] = ()

    @property
    def is_answered(self) -> bool:
        """At least one question."""
        return any(question.answer for question in self.questions)


class Interview(_Saved):
    topics: tuple[Topic, ...] = ()


def load_interview(file: Path) -> Interview:
    """Empty if there is none yet. A damaged file counts as none and is kept."""
    hint = "so prepare the interview again. Your answers are still in that file"
    return read_or_put_aside(file, Interview, hint) or Interview()


def save_interview(interview: Interview, file: Path) -> None:
    """Raises ``NotSavedError``."""
    write_json(file, interview, "your interview")
