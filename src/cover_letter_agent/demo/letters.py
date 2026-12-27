"""The recorded letters: what a model wrote once for each job of the demo."""

from collections.abc import Iterable
from pathlib import Path

from pydantic import BaseModel, ConfigDict, TypeAdapter

from cover_letter_agent.writer.types import Draft


class RecordedLetters(BaseModel):
    """The letters for one job."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    first: Draft
    corrected: Draft | None = None  # only if the check found a problem in the first one
    shorter: Draft  # after a send back


class NoLettersError(Exception):
    """Some jobs have no recorded letters, so the demo can't start."""

    def __init__(self, refs: Iterable[str]) -> None:
        super().__init__(
            f"the demo has no letters for {', '.join(refs)}. scripts/record_demo.py "
            "records them"
        )


_FILE = TypeAdapter(dict[str, RecordedLetters])


def load_letters(file: Path) -> dict[str, RecordedLetters]:
    """By the reference number of the job. Empty as long as nothing is recorded."""
    return _FILE.validate_json(file.read_bytes()) if file.exists() else {}


def save_letters(letters: dict[str, RecordedLetters], file: Path) -> None:
    """Sorted, so that a job keeps its place in the file if you record it again."""
    in_order = dict(sorted(letters.items()))
    file.write_bytes(_FILE.dump_json(in_order, indent=2, exclude_none=True) + b"\n")
