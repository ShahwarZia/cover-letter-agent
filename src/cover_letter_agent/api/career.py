"""``/career``: each job, own project and degree, with what your CV says about it.

``POST /profile/draft`` makes a new one from your CV, together with the profile. So you
check your CV only once, and the interview never needs it.
"""

from fastapi import APIRouter

from cover_letter_agent.api.errors import NoCareerError, Problem
from cover_letter_agent.api.jobs import MyFiles
from cover_letter_agent.interview.career import Career, load_career, save_career

router = APIRouter(prefix="/career")


@router.get("", responses={409: {"model": Problem}})
async def get_career(files: MyFiles) -> Career:
    career = load_career(files.career)
    if career is None:
        raise NoCareerError
    return career


@router.put("", responses={500: {"model": Problem}})
async def put_career(career: Career, files: MyFiles) -> Career:
    """Saves the whole career in place of the old one."""
    save_career(career, files.career)
    return career
