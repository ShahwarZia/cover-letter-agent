"""What the demo saves: nothing of yours, in temporary folders that are deleted."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from cover_letter_agent.demo.files import PROFILE_FILE, SIGNATURE_FILE
from cover_letter_agent.events import Report
from cover_letter_agent.found_jobs import FoundJobs
from cover_letter_agent.workflow.runs import LetterRuns, open_runs
from cover_letter_agent.writer.types import PickWriter

_PREFIX = "cover-letter-demo-"


@asynccontextmanager
async def open_demo_runs(
    pick_writer: PickWriter, report: Report
) -> AsyncGenerator[LetterRuns]:
    """The runs and the PDFs are in a temporary folder, which is deleted at the end."""
    with TemporaryDirectory(prefix=_PREFIX) as folder:
        async with open_runs(
            Path(folder) / "runs.db",
            Path(folder) / "letters",
            pick_writer,
            lambda job: SIGNATURE_FILE,  # hers, never yours
            lambda inputs: inputs,  # a letter keeps the profile that it started with
            report,
        ) as runs:
            yield runs


@asynccontextmanager
async def open_demo_found_jobs() -> AsyncGenerator[FoundJobs]:
    """So each demo starts without a search."""
    with TemporaryDirectory(prefix=_PREFIX) as folder:
        yield FoundJobs(
            Path(folder) / "found-jobs.json", Path(folder) / "known-jobs.json"
        )


@asynccontextmanager
async def open_demo_profile_file() -> AsyncGenerator[Path]:
    """A copy, so that you can save a profile in the demo too.

    Her own file belongs to the program, and nothing may write into it.
    """
    with TemporaryDirectory(prefix=_PREFIX) as folder:
        yield PROFILE_FILE.copy_into(folder)
