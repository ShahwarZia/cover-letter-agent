"""Who writes the letter, and from what. So far only a fake: no model."""

from dataclasses import dataclass
from typing import Protocol

from job_match_agent.profile import Language

from cover_letter_agent.inputs.job import Job
from cover_letter_agent.inputs.me import Place


@dataclass(frozen=True)
class LetterRequest:
    """All that a writer gets, and so all that a model sees. No contact details."""

    job: Job
    skills: tuple[str, ...]
    languages: tuple[Language, ...]
    facts: dict[str, str]  # by ID: F1, F2, ...
    places: dict[str, Place]  # by the same IDs, but empty for an old run
    comment: str  # what to change, empty for the first draft


class WriterError(Exception):
    """The writer gave no letter. The message says why, without any of your data."""


class Writer(Protocol):
    async def write(self, request: LetterRequest) -> str:
        """Returns the text of a letter. It ends without a name: the export adds it.

        Raises ``WriterError``. Any other exception counts as a bug.
        """
        ...


class FakeWriter:
    """A test letter that shows which inputs arrived."""

    async def write(self, request: LetterRequest) -> str:
        job = request.job
        paragraphs = [
            "Sehr geehrte Damen und Herren,",
            f"dies ist ein Testentwurf für die Stelle „{job.title}“ ({job.employer}).",
            next(iter(request.facts.values())),
            f"Meine Kenntnisse: {', '.join(request.skills[:3])}.",
        ]
        if request.comment:
            paragraphs.append(f"[Kommentar: {request.comment}]")
        paragraphs.append("Mit freundlichen Grüßen")
        return "\n\n".join(paragraphs)
