"""``/letters``: start a letter, watch it while it is written, and decide on it.

Only an adapter. ``desk.py`` says where each letter stands now, and ``LetterRuns`` has
the rules for a letter, the same ones as for the terminal.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import FileResponse
from job_match_mcp.args import Ref
from pydantic import BaseModel

from cover_letter_agent.api.desk import Desk, LetterDetails, LetterSummary
from cover_letter_agent.api.errors import Problem
from cover_letter_agent.api.jobs import Board, MyProfileFile, MySources
from cover_letter_agent.inputs.load import load_inputs
from cover_letter_agent.workflow.state import Decision


class NewLetter(BaseModel):
    ref: Ref  # the BA's reference number, as the job list has it


class SeenDecision(Decision):
    """What you decide, and the ``etag`` of the letter that the page has shown you.

    ``text`` is the new letter for an ``edit``, and your comment for a ``send_back``. In
    an ``edit``, all that you leave out stays as it is.
    """

    etag: str


# create_app() puts it into app.state.
def _desk(request: Request) -> Desk:
    desk: Desk = request.app.state.desk
    return desk


MyDesk = Annotated[Desk, Depends(_desk)]

router = APIRouter(prefix="/letters")


@router.post(
    "",
    status_code=202,
    responses={
        404: {"model": Problem},
        409: {"model": Problem},
        502: {"model": Problem},
    },
)
async def start_letter(
    new: NewLetter,
    desk: MyDesk,
    board: Board,
    sources: MySources,
    profile_file: MyProfileFile,
) -> LetterDetails:
    """Starts a letter and answers at once. The letter is written in the background.

    If this job already has a letter that isn't exported, you get that one. So a second
    click never costs a second letter.
    """
    sources.check_model()  # only for its error, before anything else is loaded
    letter = await desk.find(new.ref)
    if letter is None:
        # Not in the desk: the job board can take many seconds, and no other request
        # about a letter could be answered in that time.
        inputs = await load_inputs(new.ref, board, profile_file, sources.me_file)
        letter = await desk.start(inputs)
    return letter


@router.get("")
async def list_letters(desk: MyDesk) -> list[LetterSummary]:
    """All letters, also the exported ones. The last changed one comes first.

    It reads every saved letter, so it takes longer with each new one. While you wait
    for a letter, ask only for that one.
    """
    return await desk.all()


@router.get("/{run_id}", responses={404: {"model": Problem}})
async def get_letter(run_id: str, desk: MyDesk) -> LetterDetails:
    """One letter, with all that you need for its review."""
    return await desk.get(run_id)


@router.post(
    "/{run_id}/decision",
    responses={404: {"model": Problem}, 409: {"model": Problem}},
)
async def decide(run_id: str, decision: SeenDecision, desk: MyDesk) -> LetterDetails:
    """Approves, edits or sends back a letter.

    Also a failed or stopped one, if it has a text. After a send back, the new letter is
    written in the background. If the export fails, the answer is no error, but the
    letter with the state ``failed``.
    """
    plain = Decision(**decision.model_dump(exclude={"etag"}))
    return await desk.decide(run_id, plain, decision.etag)


@router.post(
    "/{run_id}/retry",
    status_code=202,
    responses={404: {"model": Problem}, 409: {"model": Problem}},
)
async def retry_letter(run_id: str, desk: MyDesk) -> LetterDetails:
    """Goes on with a failed or stopped letter, in the background."""
    return await desk.retry(run_id)


@router.delete("/{run_id}", status_code=204, responses={404: {"model": Problem}})
async def delete_letter(run_id: str, desk: MyDesk) -> None:
    """Deletes a letter for good, also while it is written. An exported PDF stays."""
    await desk.delete(run_id)


@router.get(
    "/{run_id}/file",
    response_class=FileResponse,
    responses={200: {"content": {"application/pdf": {}}}, 404: {"model": Problem}},
)
async def get_file(run_id: str, desk: MyDesk) -> FileResponse:
    """The PDF of an exported letter. The browser shows it and doesn't download it."""
    path = await desk.file(run_id)
    return FileResponse(path, filename=path.name, content_disposition_type="inline")


@router.get(
    "/{run_id}/pages/{number}",
    response_class=Response,
    responses={
        200: {"content": {"image/svg+xml": {}}},
        404: {"model": Problem},
        409: {"model": Problem},
    },
)
async def get_page(run_id: str, number: int, desk: MyDesk) -> Response:
    """A page of the finished letter as a picture.

    Before the approval it has your contact details as they are now, but never your
    signature: its space stays empty. After the export it is the page of the PDF, so it
    shows exactly what you send, also your signature.
    """
    picture = await desk.page(run_id, number)
    # no-store: the browser must not keep a picture with your contact details.
    headers = {"Cache-Control": "no-store"}
    return Response(picture, media_type="image/svg+xml", headers=headers)
