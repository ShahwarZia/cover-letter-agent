"""What happens while a letter is written.

As data and not as text, so that each reader can show it in its own way: the terminal
prints a line, and a web page needs to know which step it is.
"""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class AsksModel:
    """The first try for a draft or for a correction."""

    model: str


@dataclass(frozen=True)
class NoAnswer:
    """A model gave no usable answer."""

    model: str
    reason: str  # for example "HTTP 503"
    next_model: str | None  # the one that is asked now, None after the last one


@dataclass(frozen=True)
class AsksOnceMore:
    """After a pause, the overloaded models get a second try."""

    models: tuple[str, ...]
    pause: float  # in seconds


@dataclass(frozen=True)
class NoSchema:
    """The model takes no JSON schema, so it is asked again without one."""

    model: str


@dataclass(frozen=True)
class Corrects:
    """The check found problems, and now the writer corrects them."""

    version: int  # of the letter with the problems
    problems: tuple[str, ...]


@dataclass(frozen=True)
class NotCorrected:
    """The writer couldn't correct the letter, so you review it with its problems."""

    version: int
    reason: str


type Event = AsksModel | NoAnswer | AsksOnceMore | NoSchema | Corrects | NotCorrected

# Gets each event while a letter is written.
type Report = Callable[[Event], None]
