"""What a writer gets (``LetterRequest``) and what it gives back (``Draft``)."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Protocol

from job_match_agent.profile import Language
from pydantic import BaseModel, ConfigDict, Field

from cover_letter_agent.inputs.job import Job
from cover_letter_agent.inputs.me import Place


@dataclass(frozen=True)
class LetterRequest:
    """All that a writer gets, and so all that a model sees. No contact details.

    Your skills are missing on purpose: a letter may only claim what a fact shows.
    """

    job: Job
    languages: tuple[Language, ...]
    facts: dict[str, str]  # by ID: F1, F2, ...
    places: dict[str, Place]  # by the same IDs, but empty for an old run
    # The paragraphs of the last letter, empty for the first draft. For a correction
    # each one comes with its number and its facts, see with_facts() in prompt.py.
    previous: str
    # What to change in them, never both:
    comment: str  # yours, from a send back
    problems: tuple[str, ...]  # what the check found, for a correction
    # Sentences that you have typed and no fact shows, by ID: T1, T2, ... The new
    # letter has to keep what they say.
    typed: dict[str, str] = field(default_factory=dict)


class Paragraph(BaseModel):
    """A part of the letter, and the facts it comes from.

    A run saves it, so a field added later needs a default.
    """

    model_config = ConfigDict(frozen=True)

    facts: tuple[str, ...]  # their IDs
    text: str = Field(min_length=1)


class Draft(BaseModel):
    """What a writer writes. The rest of the letter comes from ``letter.py``."""

    model_config = ConfigDict(frozen=True)

    paragraphs: tuple[Paragraph, ...] = Field(min_length=1)
    gaps: tuple[str, ...]  # what the ad asks for and no fact shows


def with_typed(draft: Draft, typed: Mapping[str, str]) -> Draft:
    """For the writers with fixed letters: your sentences end the last paragraph."""
    if not typed:
        return draft
    *others, last = draft.paragraphs
    text = " ".join([last.text, *typed.values()])
    paragraph = Paragraph(facts=(*last.facts, *typed), text=text)
    return draft.model_copy(update={"paragraphs": (*others, paragraph)})


class WriterError(Exception):
    """The writer gave no letter. The message says why, without any of your data."""


class Writer(Protocol):
    async def write(self, request: LetterRequest) -> Draft:
        """Raises ``WriterError``. Any other exception counts as a bug."""
        ...


# Picks the writer for a job ad. It raises an error if that writer isn't ready, for
# example because there is no .env.
type PickWriter = Callable[[Job], Writer]
