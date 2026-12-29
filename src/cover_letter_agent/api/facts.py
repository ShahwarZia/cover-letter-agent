"""``/facts``: what a letter may say about you. The second part of ``me.toml``.

The interview writes facts too. No route here has an ``await``, and neither has an
approval of the interview. So the server never runs two of them at the same time, and
none can overwrite what another one has just saved.
"""

from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter
from pydantic import AfterValidator, BaseModel, ConfigDict
from pydantic_core import PydanticCustomError

from cover_letter_agent.api.errors import Problem
from cover_letter_agent.api.jobs import MyFiles
from cover_letter_agent.inputs.me import (
    Fact,
    NoContactError,
    Place,
    load_contact,
    load_facts_in_order,
)
from cover_letter_agent.inputs.save import add_new_facts, change_fact, delete_fact
from cover_letter_agent.paths import Files
from cover_letter_agent.workflow.runs import refuse_contact_details


def _in_one_line(text: str) -> str:
    """The model gets one line for each fact."""
    return " ".join(text.split())


def _real_place(place: Place) -> Place:
    if (place.kind == "work") != bool(place.employer):
        raise PydanticCustomError("place", "a job needs an employer, the rest has none")
    return place


class NewFact(BaseModel):
    """A sentence as you want it, and where it belongs."""

    model_config = ConfigDict(str_strip_whitespace=True)

    text: Annotated[Fact, AfterValidator(_in_one_line)]
    place: Annotated[Place, AfterValidator(_real_place)]


class SavedFact(BaseModel):
    id: str  # "F15". It never changes, because saved letters name it
    text: str  # can have several lines if you have written it into the file by hand
    place: Place


router = APIRouter(prefix="/facts")


@router.get("", responses={409: {"model": Problem}})
async def list_facts(files: MyFiles) -> list[SavedFact]:
    """All facts in the order of the file. Empty if there are none yet."""
    texts, places = load_facts_in_order(files.me)
    return [
        SavedFact(id=fact_id, text=text, place=places[fact_id])
        for fact_id, text in texts.items()
    ]


@router.post("", responses={409: {"model": Problem}, 500: {"model": Problem}})
async def add_fact(new: NewFact, files: MyFiles) -> SavedFact:
    """Adds a fact that you have typed yourself.

    If you have the same one already, you get that one. So a second click adds nothing.
    """
    refuse_my_contact_details("your fact", [new.text], files)
    [fact_id] = add_new_facts([(new.place, new.text)], files.me)
    return SavedFact(id=fact_id, text=new.text, place=new.place)


@router.put(
    "/{fact_id}",
    responses={
        404: {"model": Problem},
        409: {"model": Problem},
        500: {"model": Problem},
    },
)
async def put_fact(fact_id: str, new: NewFact, files: MyFiles) -> SavedFact:
    """Corrects the text or the place. There is no undo.

    A letter that isn't exported uses the new text from your next decision on.
    """
    refuse_my_contact_details("your fact", [new.text], files)
    change_fact(fact_id, new.place, new.text, files.me)
    return SavedFact(id=fact_id, text=new.text, place=new.place)


@router.delete(
    "/{fact_id}",
    status_code=204,
    responses={
        404: {"model": Problem},
        409: {"model": Problem},
        500: {"model": Problem},
    },
)
async def remove_fact(fact_id: str, files: MyFiles) -> None:
    """Deletes a fact for good. No new fact ever gets its ID."""
    delete_fact(fact_id, files.me)


def refuse_my_contact_details(where: str, texts: Sequence[str], files: Files) -> None:
    """Each letter sends your facts to a model. Raises ``ContactDetailsError``."""
    try:
        contact = load_contact(files.me)
    except NoContactError:
        return  # then nobody knows them
    for text in texts:
        refuse_contact_details(where, text, [contact])
