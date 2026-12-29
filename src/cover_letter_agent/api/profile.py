"""``/profile``: a profile from your CV.

``POST /profile/cv`` reads the file on this PC and suggests what to hide. It asks no
model, so you see the text before anybody else does.
"""

import logging
import re
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile
from job_match_agent.cv import MAX_CV_BYTES, CvError, read_cv

from cover_letter_agent.api.errors import CvProblemError, NoNameError, Problem
from cover_letter_agent.api.jobs import MySources
from cover_letter_agent.cv.hide import Piece, hide
from cover_letter_agent.inputs.me import MeError, load_me

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/profile")


# No "async": reading a PDF can take seconds. So FastAPI runs this in a thread of its
# own, and the other requests don't have to wait.
@router.post("/cv", responses={409: {"model": Problem}})
def read_my_cv(
    cv: Annotated[UploadFile, File()],
    sources: MySources,
    name: Annotated[str, Form(max_length=100)] = "",
) -> list[Piece]:
    """The whole text of a CV in pieces, with your contact details marked as hidden.

    Without a ``name``, the one from your ``me.toml`` is hidden. Nothing is saved.
    """
    name = name.strip() or _my_name(sources.me_file)
    return hide(_text_of(cv), name, date.today())


def _my_name(me_file: Path) -> str:
    try:
        return load_me(me_file).contact.name
    except MeError as exc:
        logger.warning("%s", exc)
        raise NoNameError from None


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
