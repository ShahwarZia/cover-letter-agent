"""``GET /setup``: whether this is the demo, and what a letter still needs from you.

The web app asks this first. So it knows whether to show the jobs or to help you with
one certain file.
"""

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastapi import APIRouter
from job_match_agent.profile import ProfileError
from pydantic import BaseModel

from cover_letter_agent.api.jobs import MyFiles, MySources
from cover_letter_agent.inputs.load import load_saved_profile
from cover_letter_agent.inputs.me import (
    MeError,
    NoContactError,
    NoFactsError,
    load_contact,
    load_me,
)
from cover_letter_agent.llm.settings import NoSettingsError, SettingsError

logger = logging.getLogger(__name__)

# "broken": something is there, but it can't be used.
type SetupState = Literal["ok", "missing", "broken"]


class Setup(BaseModel):
    """What a letter needs. If a part isn't ``ok``, only the terminal says why."""

    demo: bool  # a fictional person, and no model writes the letters
    profile: SetupState
    contact: SetupState  # your contact details
    me: SetupState  # all of me.toml: your contact details and at least one fact
    model: SetupState  # its settings


router = APIRouter(prefix="/setup")


@router.get("")
async def get_setup(sources: MySources, files: MyFiles) -> Setup:
    """Looks at the files and the settings anew each time, so a change counts at once.

    It doesn't ask the model. So with a wrong key, ``model`` is ``ok`` too.
    """
    return Setup(
        demo=sources.demo,
        profile=_file_state(files.profile, load_saved_profile),
        contact=_contact_state(files.me),
        me=_file_state(files.me, load_me),
        model=_model_state(sources.check_model),
    )


def _file_state(file: Path, load: Callable[[Path], object]) -> SetupState:
    try:
        load(file)
    except (ProfileError, MeError) as exc:
        logger.warning("%s", exc)
        is_missing = isinstance(exc, NoFactsError) or not file.exists()
        return "missing" if is_missing else "broken"
    return "ok"


def _contact_state(me_file: Path) -> SetupState:
    """Prints nothing: ``load_me`` finds the same mistake, and one line is enough."""
    try:
        load_contact(me_file)
    except NoContactError:
        return "missing"
    except MeError:
        return "broken"
    return "ok"


def _model_state(check: Callable[[], object]) -> SetupState:
    try:
        check()
    except SettingsError as exc:
        logger.warning("%s", exc)
        return "missing" if isinstance(exc, NoSettingsError) else "broken"
    return "ok"
