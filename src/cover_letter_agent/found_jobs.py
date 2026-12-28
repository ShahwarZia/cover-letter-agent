"""The jobs of the last search, and what the app knows about jobs from before.

So the web app shows them at once, and only a new search asks the job board. Both are
files next to the saved runs. The list has a file of its own, because it can be lost: a
new search brings it back. Nothing brings back which jobs you don't want.
"""

import logging
import os
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from job_match_agent.schema import compact_errors
from job_match_mcp.results import Counts, FoundJob
from pydantic import BaseModel, ValidationError

from cover_letter_agent.heading import short_title

NEW_FOR = timedelta(days=1)

logger = logging.getLogger(__name__)


class UsedSearch(BaseModel):
    """What was searched: the values of the request, and the rest from your profile."""

    search_terms: list[str]
    where: str
    radius_km: int
    # It was another search than the one of your profile on that day. So the web app
    # repeats these words, and not what your profile says by then.
    is_own: bool = False

    @property
    def key(self) -> str:
        """The same words and the same place are the same search, in any order.

        It is saved, so another form would make all searches look like first ones.
        """
        words = sorted({term.casefold() for term in self.search_terms})
        return f"{words} {self.where.casefold()} {self.radius_km}"


class ListedJob(FoundJob):
    short_title: str  # without "(m/w/d)"
    is_new: bool  # found for the first time in the last 24 hours
    is_hidden: bool  # you don't want it


class JobList(BaseModel):
    """The jobs of the last search, those with the most of your skills first."""

    # All three are None before the first search.
    searched_at: datetime | None
    search: UsedSearch | None  # the web app fills its search fields from it
    counts: Counts | None
    jobs: list[ListedJob]


class _LastSearch(BaseModel):
    """A new field needs a default, and none is renamed.

    An update of job-match-mcp can still change a job or the counts. Then the file can't
    be read any more, and that costs a new search. So nothing belongs in here that a
    search can't bring back.
    """

    searched_at: datetime | None = None
    search: UsedSearch | None = None
    counts: Counts | None = None
    jobs: list[FoundJob] = []


class _KnownJobs(BaseModel):
    """Only texts and times, so that no update of a package can make it unreadable.

    A new field needs a default, and none is renamed.
    """

    hidden: list[str] = []  # reference numbers of the jobs that you don't want
    first_found: dict[str, datetime] = {}  # by reference number
    first_run: dict[str, datetime] = {}  # by the key of the search


class _DamagedError(Exception):
    """A file is there, but it can't be read. The text says why."""


class FoundJobs:
    def __init__(self, last_search: Path, known_jobs: Path) -> None:
        self._last_search_file = last_search
        self._known_jobs_file = known_jobs

    def get(self) -> JobList:
        last = self._last_search()
        known = self._known_jobs()
        new = _new_jobs(last.search, known)
        return JobList(
            searched_at=last.searched_at,
            search=last.search,
            counts=last.counts,
            jobs=[
                ListedJob(
                    **job.model_dump(),
                    short_title=short_title(job.title),
                    is_new=job.ref in new,
                    is_hidden=job.ref in known.hidden,
                )
                for job in last.jobs
            ],
        )

    def save(
        self, search: UsedSearch, counts: Counts, jobs: Sequence[FoundJob]
    ) -> None:
        """Takes the place of the last search."""
        now = datetime.now(UTC)
        known = self._known_jobs()
        # What is known already keeps its time.
        known.first_found = {job.ref: now for job in jobs} | known.first_found
        # A run that missed a part of the jobs isn't the first one. Otherwise the next
        # run would mark all jobs of that part as new.
        if not counts.failed_searches:
            known.first_run = {search.key: now} | known.first_run
        _write(self._known_jobs_file, known)
        last = _LastSearch(searched_at=now, search=search, counts=counts, jobs=[*jobs])
        _write(self._last_search_file, last)

    def hide(self, ref: str, *, hidden: bool) -> None:
        """Takes a job off the list, or brings it back. It also counts for each search
        after this one."""
        known = self._known_jobs()
        others = [other for other in known.hidden if other != ref]
        known.hidden = [*others, ref] if hidden else others
        _write(self._known_jobs_file, known)

    def _last_search(self) -> _LastSearch:
        """A file that can't be read only costs a new search. So it stops nothing."""
        file = self._last_search_file
        try:
            return _read(file, _LastSearch)
        except _DamagedError as exc:
            logger.warning("%s: %s. Search again to replace it", file, exc)
            return _LastSearch()

    def _known_jobs(self) -> _KnownJobs:
        """A file that can't be read gets another name, so that no save replaces it."""
        file = self._known_jobs_file
        try:
            return _read(file, _KnownJobs)
        except _DamagedError as exc:
            kept = file.with_suffix(".broken")
            os.replace(file, kept)
            logger.warning(
                "%s: %s. It is %s now, and the jobs that you have hidden are back",
                file,
                exc,
                kept.name,
            )
            return _KnownJobs()


def _new_jobs(search: UsedSearch | None, known: _KnownJobs) -> set[str]:
    """What was found for the first time in the last 24 hours.

    But nothing from the first run of this search: its jobs are only new to the app, and
    not to the job board.
    """
    first_run = known.first_run.get(search.key) if search else None
    if first_run is None:
        return set()
    since = max(first_run, datetime.now(UTC) - NEW_FOR)
    return {ref for ref, found_at in known.first_found.items() if found_at > since}


def _read[T: BaseModel](file: Path, form: type[T]) -> T:
    """An empty one if there is no file. Raises ``_DamagedError``."""
    try:
        return form.model_validate_json(file.read_bytes())
    except FileNotFoundError:
        return form()
    except OSError as exc:
        raise _DamagedError(exc.strerror) from None
    except ValidationError as exc:
        raise _DamagedError(compact_errors(exc)) from None


def _write(file: Path, content: BaseModel) -> None:
    """First a new file, then the exchange. So a crash never leaves half a file."""
    file.parent.mkdir(parents=True, exist_ok=True)
    new = file.with_suffix(".new")
    new.write_text(content.model_dump_json(), encoding="utf-8")
    os.replace(new, file)
