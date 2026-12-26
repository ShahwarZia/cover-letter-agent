"""``GET /jobs``: the jobs for your profile.

Only an adapter. job-match-mcp plans the searches, reads the ads and compares them with
your profile, in the same way as for Claude.
"""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from job_match_agent.board import JobBoard
from job_match_agent.budget import Budget
from job_match_agent.profile import Profile
from job_match_mcp.args import RadiusKm, SearchTerms, Where
from job_match_mcp.find import JobBoardDownError, find_jobs, plan_searches
from job_match_mcp.limits import DEFAULT_LIMIT, TIME_BUDGET_S
from job_match_mcp.results import JobsFound
from pydantic import BaseModel

from cover_letter_agent.api.errors import Problem


class UsedSearch(BaseModel):
    """What was searched: the values of the request, and the rest from your profile."""

    search_terms: list[str]
    where: str
    radius_km: int


class JobList(JobsFound):
    """The jobs, those with the most of your skills first."""

    search: UsedSearch  # the web app fills its search fields from it


# FastAPI calls these two before a route that names them in Depends(), and passes in
# what they return. create_app() puts both things into app.state.
def _board(request: Request) -> JobBoard:
    board: JobBoard = request.app.state.board
    return board


def _profile(request: Request) -> Profile:
    load_profile: Callable[[], Profile] = request.app.state.load_profile
    return load_profile()


router = APIRouter(
    prefix="/jobs", responses={409: {"model": Problem}, 502: {"model": Problem}}
)


@router.get("")
async def list_jobs(
    board: Annotated[JobBoard, Depends(_board)],
    profile: Annotated[Profile, Depends(_profile)],
    search_terms: Annotated[SearchTerms | None, Query()] = None,
    where: Annotated[Where | None, Query()] = None,
    radius_km: Annotated[RadiusKm | None, Query()] = None,
) -> JobList:
    """Searches the job board. What you leave out comes from your saved profile.

    A value counts only for this request. Your saved profile never changes.
    """
    searches = plan_searches(profile, search_terms, where, radius_km)
    found = await find_jobs(
        board, profile, searches, limit=DEFAULT_LIMIT, budget=Budget(TIME_BUDGET_S)
    )
    if found.counts.failed and not found.jobs:
        # find_jobs raises this only if the searches fail too. An empty list would look
        # as if there were no jobs.
        raise JobBoardDownError
    used = UsedSearch(
        search_terms=[search.what for search in searches],
        where=searches[0].where,  # each search has the same place and radius
        radius_km=searches[0].radius_km,
    )
    return JobList(search=used, counts=found.counts, jobs=found.jobs)
