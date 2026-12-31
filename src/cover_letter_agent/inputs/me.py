"""``me.toml``: your contact details and your facts."""

import re
import tomllib
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Literal, NamedTuple, cast

from job_match_agent.schema import compact_errors
from job_match_agent.text import normalize, phrase_pattern
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    ValidatorFunctionWrapHandler,
    WrapValidator,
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
MAX_FACTS = 60  # a writer gets all of them for each letter
# Three digits, although there are fewer facts: a new one always gets the next ID, also
# if you have deleted older ones.
type FactId = Annotated[str, StringConstraints(pattern=r"^F[1-9][0-9]{0,2}$")]
MAX_FACT = 400  # characters
type Fact = Annotated[
    str, StringConstraints(max_length=MAX_FACT), AfterValidator(_not_empty)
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

    def found_in(self, text: str) -> list[str]:
        """The fields whose value is in ``text``. Their names, never the values.

        A city counts only with its postal code. Without it, "bei der Muster GmbH in
        Berlin" would look like your address.
        """
        plain = normalize(text)
        return [
            field
            for field, value in self.model_dump().items()
            if (phrase_pattern(value).search(plain) and _is_private(field, value))
            or (field == "phone" and _same_number(value, text))
        ]


def _is_private(field: str, value: str) -> bool:
    return field != "city" or any(sign.isdigit() for sign in value)


def _same_number(phone: str, text: str) -> bool:
    """030 23125001, 030/231 25 001 and +49 30 23125001 are the same number.

    So only the last seven digits count.
    """
    end = re.sub(r"\D", "", phone)[-7:]
    return len(end) == 7 and end in re.sub(r"\D", "", text)


class Place(_Table):
    """Where a fact happened, so that no letter puts it at the wrong employer.

    ``about_me`` is no place: these facts say how you work.
    """

    kind: Literal["work", "own_project", "education", "about_me"]
    employer: str = ""  # only for work


class Me(_Table):
    """What a run saves. The file itself has the shape of ``_MeFile``."""

    contact: Contact
    facts: dict[FactId, Fact] = Field(min_length=1, max_length=MAX_FACTS)
    places: dict[str, Place] = {}  # by fact ID, empty in a run from before this field


class _FactTables(_Table, str_strip_whitespace=False):
    """The tables under ``[facts]``. ``Me`` checks the IDs and the texts in them.

    Spaces stay here. Without them, the employers "X" and "X " would be the same
    key, and Pydantic would drop the facts of the first one without an error.
    """

    # By employer. The pattern: a name can't be empty.
    work: dict[Annotated[str, StringConstraints(pattern=r"\S")], dict[str, str]] = {}
    own_projects: dict[str, str] = {}
    education: dict[str, str] = {}
    about_me: dict[str, str] = {}

    def by_place(self) -> Iterator[tuple[Place, dict[str, str]]]:
        for employer, facts in self.work.items():
            yield Place(kind="work", employer=employer), facts
        yield Place(kind="own_project"), self.own_projects
        yield Place(kind="education"), self.education
        yield Place(kind="about_me"), self.about_me


def _under_a_place(tables: object, check: ValidatorFunctionWrapHandler) -> object:
    """One message for every mistake, because Pydantic's own can name an employer."""
    try:
        return check(tables)
    except ValidationError:
        raise PydanticCustomError(
            "no_place",
            'each fact must be a text under [facts.work."EMPLOYER"], '
            "[facts.own_projects], [facts.education] or [facts.about_me]",
        ) from None


def _each_id_once(tables: _FactTables) -> _FactTables:
    """TOML itself only finds an ID that is twice in the same table."""
    counts = Counter(fact_id for _, facts in tables.by_place() for fact_id in facts)
    twice = [fact_id for fact_id, count in counts.items() if count > 1]
    if twice:
        raise PydanticCustomError(
            "id_twice", "there twice: {ids}", {"ids": ", ".join(twice)}
        )
    return tables


class _MeFile(_Table):
    """``me.toml`` as you write it: each fact stands under its place."""

    contact: Contact
    facts: Annotated[
        _FactTables, WrapValidator(_under_a_place), AfterValidator(_each_id_once)
    ] = _FactTables()


class _ContactOnly(BaseModel):
    contact: Contact | None = None


class MeError(Exception):
    """``me.toml`` can't be used.

    The message never holds a value from the file or the name of an employer.
    """


class NoFactsError(MeError):
    """The file is fine, but it has no facts yet. A letter needs at least one."""


class NoContactError(MeError):
    """Your contact details aren't there yet. No file, or no ``[contact]`` in it."""


class TooManyFactsError(MeError):
    """The file is fine, but it has no room for the new facts."""


class Facts(NamedTuple):
    texts: dict[str, str]  # by ID
    places: dict[str, Place]  # by ID


def load_me(file: Path) -> Me:
    """Raises ``MeError``, or its ``NoFactsError``.

    Always "from None", because the text of a ``ValidationError`` quotes the
    values, and a traceback would show it.
    """
    content = parse_toml(file, read_text(file))
    try:
        checked = _MeFile.model_validate(content)
        if not any(table for _, table in checked.facts.by_place()):
            raise NoFactsError(f"{file}: there are no facts yet")
        return _to_me(checked)
    except ValidationError as exc:
        raise MeError(f"{file}: {compact_errors(exc)}") from None


def load_facts(file: Path) -> Facts:
    """Like ``load_me``, but having no file or no facts yet is no error.

    Raises ``MeError`` if there is a mistake in the file.
    """
    if not file.exists():
        return Facts({}, {})
    try:
        me = load_me(file)
    except NoFactsError:
        return Facts({}, {})
    return Facts(me.facts, me.places)


def load_facts_in_order(file: Path) -> Facts:
    """Like ``load_facts``, but in the order of the file, for a page that shows them.

    ``load_facts`` always puts the jobs first. A model gets them like that, so this
    order must not change with your file.
    """
    texts, places = load_facts(file)
    if not texts:
        return Facts({}, {})
    ids = _ids_in(parse_toml(file, read_text(file))["facts"])
    return Facts({fact_id: texts[fact_id] for fact_id in ids}, places)


def _ids_in(tables: object) -> Iterator[str]:
    """``load_facts`` has checked them, so here a table only holds facts or tables."""
    for name, value in cast(dict[str, object], tables).items():
        if isinstance(value, dict):
            yield from _ids_in(value)
        else:
            yield name


def load_contact(file: Path) -> Contact:
    """Only your contact details, so a mistake in a fact doesn't matter here.

    Raises ``MeError``, or its ``NoContactError``.
    """
    missing = f"{file}: there are no contact details yet"
    if not file.exists():
        raise NoContactError(missing)
    content = parse_toml(file, read_text(file))
    try:
        contact = _ContactOnly.model_validate(content).contact
    except ValidationError as exc:
        raise MeError(f"{file}: {compact_errors(exc)}") from None
    if contact is None:
        raise NoContactError(missing)
    return contact


def read_text(file: Path) -> str:
    """Raises ``MeError``."""
    try:
        # As for the FILE of edit: this drops a BOM and turns \r\n into \n.
        return file.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise MeError(f"{file}: {exc.strerror}") from None
    except UnicodeDecodeError:
        raise MeError(f"{file}: not a UTF-8 text file") from None


def parse_toml(file: Path, text: str) -> dict[str, object]:
    """Raises ``MeError``."""
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise MeError(f"{file}: {_syntax_error(exc)}") from None


def _to_me(content: _MeFile) -> Me:
    """Raises ``ValidationError`` for a wrong ID or text."""
    facts: dict[str, str] = {}
    places: dict[str, Place] = {}
    for place, table in content.facts.by_place():
        facts |= table
        places |= dict.fromkeys(table, place)
    return Me(contact=content.contact, facts=facts, places=places)


def _syntax_error(exc: tomllib.TOMLDecodeError) -> str:
    """Python's text, but not if it can quote the name of a table: an employer."""
    # All of these mean that a name is there twice.
    if exc.msg.startswith(("Cannot", "Duplicate")):
        problem = "this key or table is there twice"
    else:
        problem = exc.msg
    return f"{problem} (at line {exc.lineno}, column {exc.colno})"
