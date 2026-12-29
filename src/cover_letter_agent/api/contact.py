"""``/contact``: your name, address, email and phone number, for the head of a letter.

They are the first part of ``me.toml``. So nobody has to write this file by hand.
"""

from fastapi import APIRouter

from cover_letter_agent.api.errors import Problem
from cover_letter_agent.api.jobs import MyFiles
from cover_letter_agent.inputs.me import Contact, load_contact
from cover_letter_agent.inputs.save import save_contact

router = APIRouter(prefix="/contact")


@router.get("", responses={409: {"model": Problem}})
async def get_contact(files: MyFiles) -> Contact:
    return load_contact(files.me)


@router.put("", responses={409: {"model": Problem}, 500: {"model": Problem}})
async def put_contact(contact: Contact, files: MyFiles) -> Contact:
    """Saves them. Your facts and your comments in the file stay as they are."""
    save_contact(contact, files.me)
    return contact
