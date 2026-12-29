"""``/jobs``: the list of the last search, a new search, jobs to hide, and one job ad.

Only an adapter. job-match-mcp plans the searches, reads the ads and compares them with
your profile, in the same way as for Claude. ``FoundJobs`` remembers the list.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from job_match_agent.board import JobBoard
from job_match_agent.budget import Budget
from job_match_agent.pipeline import Search
from job_match_agent.profile import Profile
from job_match_mcp.args import RadiusKm, Ref, SearchTerms, Where
from job_match_mcp.find import (
    JobBoardDownError,
    NoPlaceError,
    find_jobs,
    plan_searches,
)
from job_match_mcp.job import job_ad
from job_match_mcp.limits import TIME_BUDGET_S
from job_match_mcp.results import JobAd
from pydantic import BaseModel

from cover_letter_agent.api.errors import Problem
from cover_letter_agent.api.sources import Sources
from cover_letter_agent.found_jobs import FoundJobs, JobList, UsedSearch
from cover_letter_agent.inputs.load import load_saved_profile

# job-match-mcp reads 30 ads, because its answer goes to a model. You look through the
# list yourself, so it can be longer. But each ad is one request to the job board.
MAX_ADS = 100


class NewSearch(BaseModel):
    """What you leave out comes from your saved profile."""

    search_terms: SearchTerms | None = None
    where: Where | None = None
    radius_km: RadiusKm | None = None


class HiddenJob(BaseModel):
    ref: Ref  # not in the URL, because some reference numbers have a slash
    hidden: bool  # False brings it back


# create_app() puts these four into app.state.
def _board(request: Request) -> JobBoard:
    board: JobBoard = request.app.state.board
    return board


def _sources(request: Request) -> Sources:
    sources: Sources = request.app.state.sources
    return sources


def _profile_file(request: Request) -> Path:
    profile_file: Path = request.app.state.profile_file
    return profile_file


def _found_jobs(request: Request) -> FoundJobs:
    found_jobs: FoundJobs = request.app.state.found_jobs
    return found_jobs


# If a route has a parameter of one of these types, FastAPI calls the function in
# Depends() first and passes in what it returns.
Board = Annotated[JobBoard, Depends(_board)]
MySources = Annotated[Sources, Depends(_sources)]
MyProfileFile = Annotated[Path, Depends(_profile_file)]
MyFoundJobs = Annotated[FoundJobs, Depends(_found_jobs)]


def _profile(profile_file: MyProfileFile) -> Profile:
    return load_saved_profile(profile_file)


MyProfile = Annotated[Profile, Depends(_profile)]

router = APIRouter(prefix="/jobs")


@router.get("")
async def list_jobs(found_jobs: MyFoundJobs) -> JobList:
    """The jobs of the last search. It never asks the job board, so it is fast.

    Before the first search the list is empty, and ``searched_at`` is null.
    """
    return found_jobs.get()


@router.post("/search", responses={409: {"model": Problem}, 502: {"model": Problem}})
async def search_jobs(
    new: NewSearch, board: Board, profile: MyProfile, found_jobs: MyFoundJobs
) -> JobList:
    """Searches the job board and saves the jobs. This takes some seconds.

    A value counts only for this search. Your saved profile never changes. If the job
    board gives no usable answer, the jobs of the last search stay.
    """
    searches = plan_searches(profile, new.search_terms, new.where, new.radius_km)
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
    if not found.jobs and (found.counts.failed or found.counts.failed_searches):
        # find_jobs raises this only if every request has failed. An empty list would
        # look as if there were no jobs, and take the place of the last one.
        raise JobBoardDownError
    used = _used(searches)
    used.is_own = _is_own(used, profile)
    found_jobs.save(used, found.counts, found.jobs)
    return found_jobs.get()


@router.post("/hidden")
async def hide_job(job: HiddenJob, found_jobs: MyFoundJobs) -> JobList:
    """Takes a job off the list or brings it back, also for all later searches.

    The job stays in the answer with ``is_hidden``, so that a page can show it again.
    """
    found_jobs.hide(job.ref, hidden=job.hidden)
    return found_jobs.get()


def _used(searches: Sequence[Search]) -> UsedSearch:
    return UsedSearch(
        search_terms=[search.what for search in searches],
        where=searches[0].where,  # each search has the same place and radius
        radius_km=searches[0].radius_km,
    )


def _is_own(used: UsedSearch, profile: Profile) -> bool:
    """Not by what the request holds: a form sends its fields also without a change."""
    try:
        of_profile = plan_searches(profile, None, None, None)
    except NoPlaceError:
        return True  # so the place is yours
    return used.key != _used(of_profile).key


# ":path" takes the whole rest of the URL, because some reference numbers have a slash.
# Without it, such an ad would get a 404, as if it were gone. It also takes the URL of
# any route below it, so a new route under /jobs/ belongs above this one.
@router.get(
    "/{ref:path}",
    responses={
        404: {"model": Problem},
        409: {"model": Problem},
        502: {"model": Problem},
    },
)
async def get_job(ref: Ref, board: Board, profile: MyProfile) -> JobAd:
    """One job ad: its text, your skills in it, and each sentence about a language.

    ``ref`` is the BA's reference number, as the job list has it.
    """
    return job_ad(ref, await board.details(ref), profile)
