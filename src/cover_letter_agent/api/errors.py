"""Turns the expected errors into answers that the web app can show.

Any other exception is a bug: the web app gets a 500 without a reason, and the
terminal shows the traceback.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from job_match_agent.profile import ProfileError
from job_match_mcp.find import JobBoardDownError, NoPlaceError
from jobsuche_client import JobsucheError
from pydantic import BaseModel

from cover_letter_agent.export.pdf import ExportError
from cover_letter_agent.files import NotSavedError
from cover_letter_agent.inputs.job import JobBoardError, JobError, JobGoneError
from cover_letter_agent.inputs.load import NoProfileError
from cover_letter_agent.inputs.me import (
    MAX_FACTS,
    MeError,
    NoContactError,
    NoFactsError,
    TooManyFactsError,
)
from cover_letter_agent.inputs.save import UnknownFactError
from cover_letter_agent.interview.answers import OtherQuestionsError, TopicDoneError
from cover_letter_agent.interview.topics import UnknownTopicError
from cover_letter_agent.llm.client import ServiceError
from cover_letter_agent.llm.settings import SettingsError
from cover_letter_agent.workflow.runs import (
    ContactDetailsError,
    NoDecisionError,
    NothingToRetryError,
    NotReviewedError,
    OutdatedError,
    StepError,
    UnknownRunError,
)

BOARD_DOWN = "the job board gave no usable answer"
JOB_GONE = "there is no such job ad, or it is gone"
NO_SETTINGS = "the settings for the model can't be used, the terminal says why"
NO_PDF = "the PDF can't be made, the terminal says why"

logger = logging.getLogger(__name__)


# Each route names its errors in responses=. The web app makes its types from the
# OpenAPI schema, so an error that isn't there doesn't exist for it.
class Problem(BaseModel):
    """Why the request failed, without any of your data."""

    detail: str  # also without a path, a URL or a text from an ad


class BeingWrittenError(Exception):
    """The letter waits in the queue or is being written.

    So it takes no decision and no retry now. ``LetterRuns`` doesn't know this error,
    because only the API has a queue.
    """

    def __init__(self) -> None:
        super().__init__("this letter is still being written")


class NoFileError(Exception):
    """The letter isn't exported yet, or somebody has deleted its PDF."""


class NoPageError(Exception):
    """The letter has fewer pages, isn't written yet or is exported already."""


class CvProblemError(Exception):
    """The CV can't be read. The text says why, without a path or a text from the CV."""


class NoNameError(Exception):
    """Neither the request nor ``me.toml`` says what your name is."""

    def __init__(self) -> None:
        super().__init__("say your name, so that the app can hide it")


class ReaderError(Exception):
    """The model has read the CV, but its answer gives no profile.

    Not a ``ProfileError``: that one says that your saved profile is damaged.
    """


class NoCareerError(Exception):
    """Your CV hasn't been read yet, or your career file was damaged."""

    def __init__(self) -> None:
        super().__init__("there is no career yet, make one from your CV first")


class NoAnswerError(Exception):
    """You haven't typed anything in this topic, so the model could only invent it."""

    def __init__(self) -> None:
        super().__init__("answer at least one question of this topic first")


class BusyError(Exception):
    """The model is already writing what this request asks for."""

    def __init__(self) -> None:
        super().__init__("the model is still working on this")


def add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def wrong_value(_: Request, exc: RequestValidationError) -> JSONResponse:
        # The same answer as FastAPI's own, but without the wrong value: that can be the
        # whole text of your CV. The field and the reason are enough.
        errors = [
            {key: value for key, value in error.items() if key != "input"}
            for error in exc.errors()
        ]
        return JSONResponse({"detail": jsonable_encoder(errors)}, 422)

    # A letter never gets here: its writer turns a ServiceError into a WriterError.
    @app.exception_handler(ServiceError)
    @app.exception_handler(ReaderError)
    async def no_new_profile(_: Request, exc: Exception) -> JSONResponse:
        logger.warning("%s", exc)
        return _answer(502, "the model gave no usable answer, the terminal says why")

    # Only the terminal says which file it is and what is wrong in it. The next two
    # errors name the field, but never its value.
    @app.exception_handler(ProfileError)
    async def damaged_profile(_: Request, exc: ProfileError) -> JSONResponse:
        # A new one from your CV is no way out: it is compared with this file first. So
        # nothing replaces what you have written into it by hand.
        logger.warning("%s", exc)
        return _answer(409, "your saved profile is damaged, the terminal says why")

    @app.exception_handler(NoProfileError)
    async def no_profile(_: Request, exc: NoProfileError) -> JSONResponse:
        logger.warning("%s", exc)
        return _answer(
            409,
            "there is no profile that can be used, make one from your CV or save one "
            "with job-match-mcp",
        )

    @app.exception_handler(NotSavedError)
    async def not_saved(_: Request, exc: NotSavedError) -> JSONResponse:
        # The text holds a path, so only the terminal gets it.
        logger.warning("%s", exc)
        return _answer(500, f"{exc.what} can't be saved, the terminal says why")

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
            return _answer(404, JOB_GONE)
        return _answer(502, BOARD_DOWN)

    # The next three are for the ad of a new letter. FastAPI takes the handler of the
    # closest class, so JobError gets only what the first two leave over.
    @app.exception_handler(JobGoneError)
    async def job_is_gone(_: Request, exc: JobGoneError) -> JSONResponse:
        return _answer(404, JOB_GONE)

    @app.exception_handler(JobBoardError)
    async def no_answer_for_a_job(_: Request, exc: JobBoardError) -> JSONResponse:
        return _answer(502, BOARD_DOWN)

    @app.exception_handler(JobError)
    async def no_text(_: Request, exc: JobError) -> JSONResponse:
        return _answer(409, "this job ad has no text, so no letter can answer it")

    # The text of the next three holds a path, so only the terminal gets it.
    # This one is only for a picture. A failed export is a StepError.
    @app.exception_handler(ExportError)
    async def no_picture(_: Request, exc: ExportError) -> JSONResponse:
        logger.warning("%s", exc)
        return _answer(409, NO_PDF)

    @app.exception_handler(MeError)
    async def damaged_me(_: Request, exc: MeError) -> JSONResponse:
        logger.warning("%s", exc)
        return _answer(409, "your me.toml can't be used, the terminal says why")

    # The next three are no mistakes in the file.
    @app.exception_handler(TooManyFactsError)
    async def too_many_facts(_: Request, exc: TooManyFactsError) -> JSONResponse:
        return _answer(
            409,
            f"there is room for {MAX_FACTS} facts. Add fewer, or delete old ones first",
        )

    @app.exception_handler(NoFactsError)
    async def no_facts(_: Request, exc: NoFactsError) -> JSONResponse:
        return _answer(409, "there are no facts yet, and a letter needs at least one")

    @app.exception_handler(NoContactError)
    async def no_contact(_: Request, exc: NoContactError) -> JSONResponse:
        return _answer(409, "there are no contact details yet, save them first")

    @app.exception_handler(SettingsError)
    async def no_settings(_: Request, exc: SettingsError) -> JSONResponse:
        logger.warning("%s", exc)
        return _answer(409, NO_SETTINGS)

    @app.exception_handler(UnknownRunError)
    async def no_letter(_: Request, exc: UnknownRunError) -> JSONResponse:
        return _answer(404, "there is no such letter")

    @app.exception_handler(UnknownFactError)
    async def no_fact(_: Request, exc: UnknownFactError) -> JSONResponse:
        return _answer(404, "there is no such fact any more, load your facts again")

    @app.exception_handler(UnknownTopicError)
    async def no_topic(_: Request, exc: UnknownTopicError) -> JSONResponse:
        return _answer(404, "there is no such topic any more, load the interview again")

    @app.exception_handler(NoFileError)
    async def no_file(_: Request, exc: NoFileError) -> JSONResponse:
        return _answer(404, "there is no PDF of this letter")

    @app.exception_handler(NoPageError)
    async def no_page(_: Request, exc: NoPageError) -> JSONResponse:
        return _answer(404, "this letter has no such page")

    # The page can show the texts of these as they are. They name a run, a version, a
    # field like "phone" or a limit for a CV, and never a value from your files.
    @app.exception_handler(BeingWrittenError)
    @app.exception_handler(ContactDetailsError)
    @app.exception_handler(CvProblemError)
    @app.exception_handler(BusyError)
    @app.exception_handler(NoAnswerError)
    @app.exception_handler(NoCareerError)
    @app.exception_handler(NoDecisionError)
    @app.exception_handler(NoNameError)
    @app.exception_handler(NothingToRetryError)
    @app.exception_handler(NotReviewedError)
    @app.exception_handler(OtherQuestionsError)
    @app.exception_handler(OutdatedError)
    @app.exception_handler(TopicDoneError)
    async def not_possible_now(_: Request, exc: Exception) -> JSONResponse:
        return _answer(409, str(exc))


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
