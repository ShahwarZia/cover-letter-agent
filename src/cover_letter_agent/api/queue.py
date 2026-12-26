"""Writes the letters one after the other, in the background.

One at a time, because a key often allows only a few requests a minute. If several
letters hit this limit together, all of them can fail.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Literal

from cover_letter_agent.api.errors import why_it_failed
from cover_letter_agent.events import AsksModel, Event, Step
from cover_letter_agent.llm.settings import SettingsError
from cover_letter_agent.workflow.runs import (
    LetterRuns,
    NothingToRetryError,
    NotReviewedError,
    StepError,
    UnknownRunError,
)

logger = logging.getLogger(__name__)


# The page gets these two as JSON, as they are.
@dataclass(frozen=True)
class Queued:
    """The letter waits for its turn."""

    before: int  # the letters that are written first, at least 1
    kind: Literal["queued"] = "queued"


@dataclass(frozen=True)
class Writing:
    """The letter is being written now."""

    since: datetime
    step: Step | None = None  # the last one, None at the start
    kind: Literal["writing"] = "writing"


class LetterQueue:
    """Get one from ``open_queue``.

    It holds only the IDs of the runs. Everything else is saved in the run itself. So
    no letter is lost if the server stops: ``retry`` goes on with it.
    """

    def __init__(self, runs: LetterRuns) -> None:
        self._runs = runs
        # The run that is being written. None only if no other one waits.
        self._now: tuple[str, Writing] | None = None
        self._waiting: list[str] = []
        self._worker: asyncio.Task[None] | None = None
        self.reasons: dict[str, str] = {}  # why the last try failed, by run

    def add(self, run_id: str) -> None:
        """The letter is written after the ones that wait already."""
        self.reasons.pop(run_id, None)
        self._waiting.append(run_id)
        if self._now is None:
            self._start()

    async def remove(self, run_id: str) -> None:
        """Takes a letter out, if it is in the queue. The other ones are still written.

        If it is being written, this stops it. Nothing of it is saved any more when this
        returns, so then the run can be deleted.
        """
        self.reasons.pop(run_id, None)
        if run_id in self._waiting:
            self._waiting.remove(run_id)
        elif self._now is not None and self._now[0] == run_id:
            await self.stop()
            self._start()

    def states(self) -> dict[str, Writing | Queued]:
        """The letters that are not done yet, by the ID of their run.

        Ask this first and read the runs after that. The other way round, a letter that
        gets ready in between would look as if it had been stopped.
        """
        if self._now is None:
            return {}
        run_id, writing = self._now
        states: dict[str, Writing | Queued] = {run_id: writing}
        for before, run_id in enumerate(self._waiting, start=1):
            states[run_id] = Queued(before)
        return states

    def report(self, event: Event) -> None:
        """Gets what happens while a letter is written, and keeps the last step.

        ``AsksModel`` is no step for the page. It also comes right after ``Corrects``,
        and then the page couldn't show any more that the letter is being corrected.
        """
        if self._now is not None and not isinstance(event, AsksModel):
            run_id, writing = self._now
            self._now = run_id, replace(writing, step=event)

    async def stop(self) -> None:
        """Stops the writing. Returns when nothing is being written any more."""
        if self._worker is not None:
            self._worker.cancel()
            # Not "await self._worker": that would raise the worker's CancelledError.
            await asyncio.wait([self._worker])

    def _start(self) -> None:
        """Writes the letters that wait."""
        # Not only in _work(), because that starts a moment later. Until then the letter
        # would look as if it waited for another one.
        self._now = self._next()
        self._worker = asyncio.create_task(self._work())

    async def _work(self) -> None:
        """Ends when no letter waits any more. The next ``add`` starts it again."""
        while self._now is not None:
            run_id, _ = self._now
            await self._write(run_id)
            self._now = self._next()

    def _next(self) -> tuple[str, Writing] | None:
        if not self._waiting:
            return None
        return self._waiting.pop(0), Writing(since=datetime.now(UTC))

    async def _write(self, run_id: str) -> None:
        """Raises no error, because the other letters must still be written."""
        try:
            await self._runs.retry(run_id)
        except (StepError, SettingsError) as exc:
            self.reasons[run_id] = why_it_failed(exc)
        except NothingToRetryError, NotReviewedError, UnknownRunError:
            pass  # no bug: you have worked on this run in the terminal meanwhile
        except Exception:
            logger.exception("a bug has stopped the letter of run %s", run_id)


@asynccontextmanager
async def open_queue(runs: LetterRuns) -> AsyncGenerator[LetterQueue]:
    """Stops the writing at the end and waits for that.

    Open it after ``runs``, so that it stops before their file is closed.
    """
    queue = LetterQueue(runs)
    try:
        yield queue
    finally:
        await queue.stop()
