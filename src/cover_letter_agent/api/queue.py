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

from cover_letter_agent.api.errors import why_it_failed
from cover_letter_agent.events import AsksModel, Event
from cover_letter_agent.llm.settings import SettingsError
from cover_letter_agent.workflow.runs import (
    LetterRuns,
    NothingToRetryError,
    NotReviewedError,
    StepError,
    UnknownRunError,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Queued:
    """The letter waits for its turn."""

    before: int  # the letters that are written first, at least 1


@dataclass(frozen=True)
class Writing:
    """The letter is being written now."""

    run_id: str
    since: datetime
    event: Event | None = None  # the last one


class LetterQueue:
    """Get one from ``open_queue``.

    It holds only the IDs of the runs. Everything else is saved in the run itself. So
    no letter is lost if the server stops: ``retry`` goes on with it.
    """

    def __init__(self, runs: LetterRuns) -> None:
        self._runs = runs
        self._now: Writing | None = None  # None only if no other letter waits
        self._waiting: list[str] = []
        self._worker: asyncio.Task[None] | None = None
        self.reasons: dict[str, str] = {}  # why the last try failed, by run

    def add(self, run_id: str) -> None:
        """The letter is written after the ones that wait already."""
        self.reasons.pop(run_id, None)
        self._waiting.append(run_id)
        if self._now is None:
            # Not in _work(), because that starts a moment later. Until then the letter
            # would look as if it waited for another one.
            self._now = self._next()
            self._worker = asyncio.create_task(self._work())

    def states(self) -> dict[str, Writing | Queued]:
        """The letters that are not done yet, by the ID of their run.

        Ask this first and read the runs after that. The other way round, a letter that
        gets ready in between would look as if it had been stopped.
        """
        if self._now is None:
            return {}
        states: dict[str, Writing | Queued] = {self._now.run_id: self._now}
        for before, run_id in enumerate(self._waiting, start=1):
            states[run_id] = Queued(before)
        return states

    def report(self, event: Event) -> None:
        """Gets what happens while a letter is written, and keeps the last event.

        But never ``AsksModel``. It also comes right after ``Corrects``, and then the
        page couldn't show any more that the letter is being corrected.
        """
        if self._now is not None and not isinstance(event, AsksModel):
            self._now = replace(self._now, event=event)

    async def stop(self) -> None:
        """Stops the writing. Returns when nothing is being written any more."""
        if self._worker is not None:
            self._worker.cancel()
            # Not "await self._worker": that would raise the worker's CancelledError.
            await asyncio.wait([self._worker])

    async def _work(self) -> None:
        """Ends when no letter waits any more. The next ``add`` starts it again."""
        while self._now is not None:
            await self._write(self._now.run_id)
            self._now = self._next()

    def _next(self) -> Writing | None:
        if not self._waiting:
            return None
        return Writing(self._waiting.pop(0), since=datetime.now(UTC))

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
