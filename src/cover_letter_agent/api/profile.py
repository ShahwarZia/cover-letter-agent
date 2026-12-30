"""``/profile``: your saved profile, and a new one from your CV.

1. ``POST /profile/cv`` reads the file on this PC and suggests what to hide. It asks no
   model, so you see the text before anybody else does.
2. ``POST /profile/draft`` sends the text that you still see to the model, and says what
   is new and what is gone. It saves nothing. The career comes from the same text.
3. You choose. ``PUT /profile`` saves the profile, and ``PUT /career`` the career.
"""

import logging
import re
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile
from job_match_agent.cv import MAX_CV_BYTES, MAX_CV_CHARS, CvError, clean_text, read_cv
from job_match_agent.llm.chat import ChatModel
from job_match_agent.profile import (
    Dropped,
    Profile,
    ProfileError,
    extract_profile,
    save_profile,
)
from pydantic import BaseModel, StringConstraints

from cover_letter_agent.api.errors import (
    CvProblemError,
    NoNameError,
    Problem,
    ReaderError,
)
from cover_letter_agent.api.jobs import MyFiles, MyProfile, MySources
from cover_letter_agent.cv.career import extract_career
from cover_letter_agent.cv.compare import (
    Entries,
    gone_entries,
    gone_stations,
    new_entries,
    new_stations,
    with_my_names,
)
from cover_letter_agent.cv.hide import Piece, hide
from cover_letter_agent.files import NotSavedError
from cover_letter_agent.inputs.load import load_saved_profile
from cover_letter_agent.inputs.me import MeError, load_contact
from cover_letter_agent.interview.career import Career, Station, load_career
from cover_letter_agent.llm.client import ServiceError

logger = logging.getLogger(__name__)


class VisibleText(BaseModel):
    """The text of the CV without the parts that you have hidden."""

    text: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_CV_CHARS),
    ]


class DraftCareer(BaseModel):
    """The same as in ``DraftProfile``, but for your career."""

    career: Career
    new: tuple[Station, ...]
    gone: tuple[Station, ...]
    left_out: tuple[Dropped, ...]


class DraftProfile(BaseModel):
    """What you choose from. Nothing of it is saved yet."""

    # Your saved profile without a change, or the new one if you have none.
    profile: Profile
    new: Entries  # only in the CV. Empty if you have no saved profile
    gone: Entries  # only in your saved profile, also empty without one
    left_out: tuple[Dropped, ...]  # what the model wrote and the CV doesn't show
    # From a request of its own. Null if that one has failed: then your saved career
    # stays as it is, and you still get your profile.
    career: DraftCareer | None


router = APIRouter(prefix="/profile")


@router.get("", responses={409: {"model": Problem}})
async def get_profile(profile: MyProfile) -> Profile:
    return profile


@router.put("", responses={500: {"model": Problem}})
async def put_profile(profile: Profile, files: MyFiles) -> Profile:
    """Saves the whole profile in place of the old one. It counts at once."""
    try:
        save_profile(profile, files.profile, force=True)
    except ProfileError as exc:
        raise NotSavedError("the profile", str(exc)) from None
    return profile


# No "async": reading a PDF can take seconds. So FastAPI runs this in a thread of its
# own, and the other requests don't have to wait.
@router.post("/cv", responses={409: {"model": Problem}})
def read_my_cv(
    cv: Annotated[UploadFile, File()],
    files: MyFiles,
    name: Annotated[str, Form(max_length=100)] = "",
) -> list[Piece]:
    """The whole text of a CV in pieces, with your contact details marked as hidden.

    Without a ``name``, the one from your ``me.toml`` is hidden. Nothing is saved.
    """
    name = name.strip() or _my_name(files.me)
    return hide(_text_of(cv), name, date.today())


@router.post("/draft", responses={409: {"model": Problem}, 502: {"model": Problem}})
async def draft_profile(
    visible: VisibleText, sources: MySources, files: MyFiles
) -> DraftProfile:
    """Lets the model write a profile and a career, and compares them with yours.

    These are two requests, so it takes some seconds. The code drops what the CV doesn't
    show.
    """
    # Before the model: if your file is damaged, that costs no request.
    saved = load_saved_profile(files.profile) if files.profile.exists() else None
    text = clean_text(visible.text)
    reader = sources.pick_reader()
    try:
        found = await extract_profile(reader, text)
    except ProfileError as exc:
        raise ReaderError(str(exc)) from None
    # Your own city is hidden, so the model takes one of an employer. Never use it.
    left_out = tuple(entry for entry in found.dropped if entry.field != "city")
    # Only after the profile: if that one fails, there is no second request.
    career = await _draft_career(reader, text, files.career)
    if saved is None:
        new = found.profile.model_copy(update={"city": _my_city(files.me)})
        return DraftProfile(
            profile=new, new=Entries(), gone=Entries(), left_out=left_out, career=career
        )
    new = with_my_names(saved, found.profile)
    return DraftProfile(
        profile=saved,
        new=new_entries(saved, new),
        gone=gone_entries(saved, new, text),
        left_out=left_out,
        career=career,
    )


async def _draft_career(
    reader: ChatModel, text: str, career_file: Path
) -> DraftCareer | None:
    """None if the model gives no career. The terminal says why."""
    try:
        found, left_out = await extract_career(reader, text)
    except ServiceError as exc:
        logger.warning("no career: %s", exc)
        return None
    saved = load_career(career_file)
    if saved is None:
        return DraftCareer(career=found, new=(), gone=(), left_out=left_out)
    return DraftCareer(
        career=saved,
        new=new_stations(saved, found),
        gone=gone_stations(saved, found, text),
        left_out=left_out,
    )


def _my_name(me_file: Path) -> str:
    try:
        return load_contact(me_file).name
    except MeError as exc:
        logger.warning("%s", exc)
        raise NoNameError from None


def _my_city(me_file: Path) -> str | None:
    """Without the postal code. None if ``me.toml`` can't say it: you can type it."""
    try:
        city = load_contact(me_file).city
    except MeError:
        return None
    return re.sub(r"^(?:[A-Z]{1,2}-)?\d{4,5}\b\s*", "", city) or None


def _text_of(cv: UploadFile) -> str:
    """Raises ``CvProblemError``."""
    # One byte more than allowed, so that read_cv sees that the file is too large.
    data = cv.file.read(MAX_CV_BYTES + 1)
    # read_cv takes a path and goes by its ending. Take nothing else from the name of
    # the upload: it can hold your name or a path.
    ending = re.search(r"\.[a-z]{1,5}$", (cv.filename or "").lower())
    with TemporaryDirectory(prefix="cover-letter-cv-") as folder:
        file = Path(folder) / f"cv{ending[0] if ending else ''}"
        file.write_bytes(data)
        try:
            return read_cv(file)
        except CvError as exc:
            # The text starts with the path. The rest helps you.
            raise CvProblemError(str(exc).removeprefix(f"{file}: ")) from None
