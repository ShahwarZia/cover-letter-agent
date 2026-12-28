"""The jobs of the last search, saved in one file next to the saved runs.

So the web app shows them at once, and only a new search asks the job board.
"""

import logging
import os
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from job_match_agent.schema import compact_errors
from job_match_mcp.results import Counts, FoundJob
from pydantic import BaseModel, ValidationError

from cover_letter_agent.heading import short_title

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
        """The same words and the same place are the same search, in any order."""
        words = sorted({term.casefold() for term in self.search_terms})
        return f"{words} {self.where.casefold()} {self.radius_km}"


class ListedJob(FoundJob):
    short_title: str  # without "(m/w/d)"


class JobList(BaseModel):
    """The jobs of the last search, those with the most of your skills first."""

    # All three are None before the first search.
    searched_at: datetime | None
    search: UsedSearch | None  # the web app fills its search fields from it
    counts: Counts | None
    jobs: list[ListedJob]


class _Saved(BaseModel):
    """A new field needs a default, and none is renamed.

    An update of job-match-mcp can still change a job or the counts. Then the file can't
    be read any more, and that costs a new search. So nothing belongs in here that a
    search can't bring back.
    """

    searched_at: datetime | None = None
    search: UsedSearch | None = None
    counts: Counts | None = None
    jobs: list[FoundJob] = []


class FoundJobs:
    def __init__(self, file: Path) -> None:
        self._file = file

    def get(self) -> JobList:
        saved = self._load()
        return JobList(
            searched_at=saved.searched_at,
            search=saved.search,
            counts=saved.counts,
            jobs=[
                ListedJob(**job.model_dump(), short_title=short_title(job.title))
                for job in saved.jobs
            ],
        )

    def save(
        self, search: UsedSearch, counts: Counts, jobs: Sequence[FoundJob]
    ) -> None:
        """Takes the place of the last search."""
        saved = _Saved(
            searched_at=datetime.now(UTC), search=search, counts=counts, jobs=[*jobs]
        )
        _write(self._file, saved)

    def _load(self) -> _Saved:
        """A file that can't be read only costs a new search. So it stops nothing."""
        try:
            return _Saved.model_validate_json(self._file.read_bytes())
        except FileNotFoundError:
            return _Saved()
        except OSError as exc:
            reason = exc.strerror
        except ValidationError as exc:
            reason = compact_errors(exc)
        logger.warning("%s: %s. Search again to replace it", self._file, reason)
        return _Saved()


def _write(file: Path, content: BaseModel) -> None:
    """First a new file, then the exchange. So a crash never leaves half a file."""
    file.parent.mkdir(parents=True, exist_ok=True)
    new = file.with_suffix(".new")
    new.write_text(content.model_dump_json(), encoding="utf-8")
    os.replace(new, file)
