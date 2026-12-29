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

from cover_letter_agent.api.jobs import MyProfileFile, MySources
from cover_letter_agent.inputs.load import load_saved_profile
from cover_letter_agent.inputs.me import MeError, load_me
from cover_letter_agent.llm.settings import NoSettingsError, SettingsError

logger = logging.getLogger(__name__)

# "broken": something is there, but it can't be used.
type SetupState = Literal["ok", "missing", "broken"]


class Setup(BaseModel):
    """What a letter needs. If a part isn't ``ok``, only the terminal says why."""

    demo: bool  # a fictional person, and no model writes the letters
    profile: SetupState
    me: SetupState  # your contact details and your facts
    model: SetupState  # its settings


router = APIRouter(prefix="/setup")


@router.get("")
async def get_setup(sources: MySources, profile_file: MyProfileFile) -> Setup:
    """Looks at the files and the settings anew each time, so a change counts at once.

    It doesn't ask the model. So with a wrong key, ``model`` is ``ok`` too.
    """
    return Setup(
        demo=sources.demo,
        profile=_file_state(profile_file, load_saved_profile),
        me=_file_state(sources.me_file, load_me),
        model=_model_state(sources.check_model),
    )


def _file_state(file: Path, load: Callable[[Path], object]) -> SetupState:
    try:
        load(file)
    except (ProfileError, MeError) as exc:
        logger.warning("%s", exc)
        return "broken" if file.exists() else "missing"
    return "ok"


def _model_state(check: Callable[[], object]) -> SetupState:
    try:
        check()
    except SettingsError as exc:
        logger.warning("%s", exc)
        return "missing" if isinstance(exc, NoSettingsError) else "broken"
    return "ok"
