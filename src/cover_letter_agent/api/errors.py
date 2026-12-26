"""Turns the expected errors into answers that the web app can show.

Any other exception is a bug: the web app gets a 500 without a reason, and the
terminal shows the traceback.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from job_match_agent.profile import ProfileError
from job_match_mcp.find import JobBoardDownError, NoPlaceError
from jobsuche_client import JobsucheError
from pydantic import BaseModel

from cover_letter_agent.llm.settings import SettingsError
from cover_letter_agent.workflow.runs import StepError

BOARD_DOWN = "the job board gave no usable answer"
NO_SETTINGS = "the settings for the model can't be used, the terminal says why"
NO_PDF = "the PDF can't be made, the terminal says why"

logger = logging.getLogger(__name__)


# Each route names its errors in responses=. The web app makes its types from the
# OpenAPI schema, so an error that isn't there doesn't exist for it.
class Problem(BaseModel):
    """Why the request failed, without any of your data."""

    detail: str  # also without a path, a URL or a text from an ad


def add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ProfileError)
    async def no_profile(_: Request, exc: ProfileError) -> JSONResponse:
        # Only the terminal says which file it is and what is wrong in it. The error
        # names the field, but never its value.
        logger.warning("%s", exc)
        return _answer(
            409, "there is no profile that can be used, save one with job-match-mcp"
        )

    @app.exception_handler(NoPlaceError)
    async def no_place(_: Request, exc: NoPlaceError) -> JSONResponse:
        return _answer(409, "your profile has no city, so say where to search")

    @app.exception_handler(JobBoardDownError)
    async def no_jobs(_: Request, exc: JobBoardDownError) -> JSONResponse:
        return _answer(502, BOARD_DOWN)

    # Only for a single ad. In a search, find_jobs counts this error and goes on.
    @app.exception_handler(JobsucheError)
    async def no_ad(_: Request, exc: JobsucheError) -> JSONResponse:
        if exc.status_code == 404:
            return _answer(404, "there is no such job ad, or it is gone")
        return _answer(502, BOARD_DOWN)


def why_it_failed(exc: StepError | SettingsError) -> str:
    """Why a letter has failed, as the web app may show it.

    The text of a failed export and of a wrong setting can hold a path. So only the
    terminal gets that one.
    """
    if isinstance(exc, StepError) and exc.letter.failed_step != "export":
        return str(exc)
    logger.warning("%s", exc)
    return NO_PDF if isinstance(exc, StepError) else NO_SETTINGS


def _answer(status: int, detail: str) -> JSONResponse:
    return JSONResponse(Problem(detail=detail).model_dump(), status)
