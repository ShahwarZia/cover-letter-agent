"""The saved runs of the demo: without anything of yours, and gone at the end."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from cover_letter_agent.demo.files import SIGNATURE_FILE
from cover_letter_agent.events import Report
from cover_letter_agent.workflow.runs import LetterRuns, open_runs
from cover_letter_agent.writer.types import PickWriter


@asynccontextmanager
async def open_demo_runs(
    pick_writer: PickWriter, report: Report
) -> AsyncGenerator[LetterRuns]:
    """The runs and the PDFs are in a temporary folder, which is deleted at the end."""
    with TemporaryDirectory(prefix="cover-letter-demo-") as folder:
        async with open_runs(
            Path(folder) / "runs.db",
            Path(folder) / "letters",
            pick_writer,
            lambda job: SIGNATURE_FILE,  # hers, never yours
            lambda inputs: inputs,  # the files of the demo never change
            report,
        ) as runs:
            yield runs
