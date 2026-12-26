"""The job board of the BA, and a wrapper that gives all its failures one error."""

import logging
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager

from job_match_agent.board import JobBoard
from job_match_mcp.limits import BA_MAX_RETRIES, BA_TIMEOUT_S
from jobsuche_client import JobDetails, JobsucheClient, JobsucheError, SearchResult

# Opens a job board and closes it again. Tests give their own.
type OpenBoard = Callable[[], AbstractAsyncContextManager[JobBoard]]

logger = logging.getLogger(__name__)


def open_ba() -> JobsucheClient:
    """The real job board, with the same limits as in job-match-mcp."""
    return JobsucheClient(timeout=BA_TIMEOUT_S, max_retries=BA_MAX_RETRIES)


class SafeBoard:
    """Passes each call on to another job board, and raises only ``JobsucheError``.

    If the BA sends an answer in another form, ``JobsucheClient`` raises a
    ``ValueError``. ``find_jobs`` doesn't expect that one, so a single odd ad would
    hide all other jobs. After a ``JobsucheError`` it counts the ad as failed and
    goes on with the next one.
    """

    def __init__(self, board: JobBoard) -> None:
        self._board = board

    async def search(
        self,
        what: str | None = None,
        where: str | None = None,
        *,
        radius_km: int | None = None,
        size: int = 25,
    ) -> SearchResult:
        return await _read(
            self._board.search(what, where, radius_km=radius_km, size=size)
        )

    async def details(self, reference_number: str) -> JobDetails:
        return await _read(self._board.details(reference_number))


async def _read[T](answer: Awaitable[T]) -> T:
    try:
        return await answer
    except ValueError:
        # Bad JSON, bad bytes and missing fields are all ValueErrors. Their text can
        # quote the ad, so the log says only that it happened. "from None" keeps the
        # text out of a traceback too.
        logger.warning("the job board sent an answer that can't be read")
        # Without a status, it counts like an answer that never arrived.
        raise JobsucheError(status_code=None, url="") from None
