"""``/letters``: start a letter, and watch it while it is written.

Only an adapter. ``desk.py`` says where each letter stands now, and ``LetterRuns`` has
the rules for a letter, the same ones as for the terminal.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from job_match_mcp.args import Ref
from pydantic import BaseModel

from cover_letter_agent.api.desk import Desk, LetterDetails, LetterSummary
from cover_letter_agent.api.errors import Problem
from cover_letter_agent.api.jobs import Board
from cover_letter_agent.inputs.load import load_inputs
from cover_letter_agent.llm.settings import load_settings
from cover_letter_agent.paths import me_file, profile_file


class NewLetter(BaseModel):
    ref: Ref  # the BA's reference number, as the job list has it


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
async def start_letter(new: NewLetter, desk: MyDesk, board: Board) -> LetterDetails:
    """Starts a letter and answers at once. The letter is written in the background.

    If this job already has a letter that isn't exported, you get that one. So a second
    click never costs a second letter.
    """
    load_settings()  # only for its error, before anything else is loaded
    letter = await desk.find(new.ref)
    if letter is None:
        # Not in the desk: the job board can take many seconds, and no other request
        # about a letter could be answered in that time.
        inputs = await load_inputs(new.ref, board, profile_file(), me_file())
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
