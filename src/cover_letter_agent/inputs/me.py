"""``me.toml``: your contact details and your facts."""

import tomllib
from pathlib import Path
from typing import Annotated

from job_match_agent.schema import compact_errors
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
)
from pydantic_core import PydanticCustomError


def _not_empty(text: str) -> str:
    """``min_length=1`` would say "String should have at least 1 character"."""
    if not text:
        raise PydanticCustomError("empty", "is empty")
    return text


type ContactText = Annotated[
    str, StringConstraints(max_length=100), AfterValidator(_not_empty)
]
type FactId = Annotated[str, StringConstraints(pattern=r"^F[1-9][0-9]?$")]
type Fact = Annotated[
    str, StringConstraints(max_length=400), AfterValidator(_not_empty)
]


class _Table(BaseModel):
    """An unknown key is an error, because it is likely a typo."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)


class Contact(_Table):
    """For the export only. The writer never gets these."""

    name: ContactText
    street: ContactText
    city: ContactText
    email: ContactText
    phone: ContactText


class Me(_Table):
    contact: Contact
    facts: dict[FactId, Fact] = Field(min_length=1, max_length=30)


class MeError(Exception):
    """``me.toml`` can't be used. The message never holds a value from the file."""


def load_me(file: Path) -> Me:
    """Raises ``MeError``.

    Always "from None", because the text of a ``ValidationError`` quotes the
    values, and a traceback would show it.
    """
    try:
        # As for the FILE of edit: this drops a BOM and turns \r\n into \n.
        text = file.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise MeError(f"{file}: {exc.strerror}") from None
    except UnicodeDecodeError:
        raise MeError(f"{file}: not a UTF-8 text file") from None
    try:
        return Me.model_validate(tomllib.loads(text))
    except tomllib.TOMLDecodeError as exc:
        raise MeError(f"{file}: {exc}") from None
    except ValidationError as exc:
        raise MeError(f"{file}: {compact_errors(exc)}") from None
