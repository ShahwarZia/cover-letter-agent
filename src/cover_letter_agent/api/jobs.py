"""``GET /jobs``: the jobs for your profile. ``GET /jobs/{ref}``: one job ad.

Only an adapter. job-match-mcp plans the searches, reads the ads and compares them with
your profile, in the same way as for Claude.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from job_match_agent.board import JobBoard
from job_match_agent.budget import Budget
from job_match_agent.profile import Profile
from job_match_mcp.args import RadiusKm, Ref, SearchTerms, Where
from job_match_mcp.find import JobBoardDownError, find_jobs, plan_searches
from job_match_mcp.job import job_ad
from job_match_mcp.limits import TIME_BUDGET_S
from job_match_mcp.results import JobAd, JobsFound
from pydantic import BaseModel

from cover_letter_agent.api.errors import Problem
from cover_letter_agent.api.sources import Sources
from cover_letter_agent.inputs.load import load_saved_profile

# job-match-mcp reads 30 ads, because its answer goes to a model. You look through the
# list yourself, so it can be longer. But each ad is one request to the job board.
MAX_ADS = 100


class UsedSearch(BaseModel):
    """What was searched: the values of the request, and the rest from your profile."""

    search_terms: list[str]
    where: str
    radius_km: int


class JobList(JobsFound):
    """The jobs, those with the most of your skills first."""

    search: UsedSearch  # the web app fills its search fields from it


# create_app() puts both things into app.state.
def _board(request: Request) -> JobBoard:
    board: JobBoard = request.app.state.board
    return board


def _sources(request: Request) -> Sources:
    sources: Sources = request.app.state.sources
    return sources


# If a route has a parameter of one of these types, FastAPI calls the function in
# Depends() first and passes in what it returns.
Board = Annotated[JobBoard, Depends(_board)]
MySources = Annotated[Sources, Depends(_sources)]


def _profile(sources: MySources) -> Profile:
    return load_saved_profile(sources.profile_file)


MyProfile = Annotated[Profile, Depends(_profile)]

router = APIRouter(
    prefix="/jobs", responses={409: {"model": Problem}, 502: {"model": Problem}}
)


@router.get("")
async def list_jobs(
    board: Board,
    profile: MyProfile,
    search_terms: Annotated[SearchTerms | None, Query()] = None,
    where: Annotated[Where | None, Query()] = None,
    radius_km: Annotated[RadiusKm | None, Query()] = None,
) -> JobList:
    """Searches the job board. What you leave out comes from your saved profile.

    A value counts only for this request. Your saved profile never changes.
    """
    searches = plan_searches(profile, search_terms, where, radius_km)
    found = await find_jobs(
        board,
        profile,
        searches,
        limit=MAX_ADS,
        budget=Budget(TIME_BUDGET_S),
        # Each word is a search of its own. A single word gets all of the results.
        results_per_search=MAX_ADS // len(searches),
        max_ads=MAX_ADS,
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


# ":path" takes the whole rest of the URL, because some reference numbers have a slash.
# Without it, such an ad would get a 404, as if it were gone. It also takes the URL of
# any route below it, so a new route under /jobs/ belongs above this one.
@router.get("/{ref:path}", responses={404: {"model": Problem}})
async def get_job(ref: Ref, board: Board, profile: MyProfile) -> JobAd:
    """One job ad: its text, your skills in it, and each sentence about a language.

    ``ref`` is the BA's reference number, as the job list has it.
    """
    return job_ad(ref, await board.details(ref), profile)
