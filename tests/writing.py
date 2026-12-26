"""For the tests that watch a letter while it is written: the queue, the desk, the API.

A writer that waits for the test, and the saved runs with the queue.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path

from cover_letter_agent.api.queue import LetterQueue, open_queue
from cover_letter_agent.events import Event, Report
from cover_letter_agent.export.signature import find_signature
from cover_letter_agent.inputs.load import refresh_inputs
from cover_letter_agent.paths import me_file, profile_file, signature_file
from cover_letter_agent.workflow.runs import LetterRuns, open_runs
from cover_letter_agent.writer.types import (
    Draft,
    LetterRequest,
    Paragraph,
    PickWriter,
)

DRAFT = Draft(
    paragraphs=(Paragraph(facts=("F1",), text="Seit 2022 baue ich Webanwendungen."),),
    gaps=("Kubernetes",),
)
FALSE_DRAFT = Draft(
    paragraphs=(Paragraph(facts=("F1",), text="Seit 2018 baue ich Webanwendungen."),),
    gaps=(),
)


class WaitingWriter:
    """Writes until the test gives it an answer, so the test can look around."""

    def __init__(self) -> None:
        self.asked: asyncio.Queue[str] = asyncio.Queue()  # the titles of the jobs
        self.answers: asyncio.Queue[Draft | Exception] = asyncio.Queue()
        self.is_writing = False

    async def write(self, request: LetterRequest) -> Draft:
        self.asked.put_nowait(request.job.title)
        self.is_writing = True
        try:
            answer = await self.answers.get()
        finally:
            self.is_writing = False
        if isinstance(answer, Exception):
            raise answer
        return answer


def open_test_runs(
    folder: Path, pick_writer: PickWriter, report: Report
) -> AbstractAsyncContextManager[LetterRuns]:
    """My files and my signature are the ones in the data folder of the test."""
    return open_runs(
        folder / "runs.db",
        folder / "letters",
        pick_writer,
        lambda job: find_signature(signature_file()),
        lambda inputs: refresh_inputs(inputs, profile_file(), me_file()),
        report,
    )


@asynccontextmanager
async def open_runs_and_queue(
    folder: Path, pick_writer: PickWriter
) -> AsyncIterator[tuple[LetterRuns, LetterQueue]]:
    def report(event: Event) -> None:
        queue.report(event)

    async with (
        open_test_runs(folder, pick_writer, report) as runs,
        open_queue(runs) as queue,
    ):
        yield runs, queue


async def until_all_are_done(queue: LetterQueue) -> None:
    for _ in range(500):
        if not queue.states():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the queue still has letters")
