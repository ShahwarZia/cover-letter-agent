"""Writes into ``me.toml``. Your comments, the order and all other values stay.

Python itself can only read TOML. tomlkit keeps the text of the file and changes only
one part of it.
"""

import re
from collections.abc import MutableMapping, Sequence
from pathlib import Path
from typing import cast

import tomlkit
from tomlkit.items import Comment, InlineTable, Item, Table

from cover_letter_agent.files import write_text
from cover_letter_agent.inputs.me import (
    MAX_FACTS,
    Contact,
    Facts,
    MeError,
    Place,
    TooManyFactsError,
    load_contact,
    load_facts,
    parse_toml,
    read_text,
)

# Any table of tomlkit. It has several classes for them, and not all of them are a
# Table: one is for a table that stands in the file in several parts.
type _AnyTable = MutableMapping[str, object]

_TABLES = {
    "work": "work",
    "own_project": "own_projects",
    "education": "education",
    "about_me": "about_me",
}
# The line that delete_fact writes. You can add a reason behind it.
_DELETED = re.compile(r"(?m)^[ \t]*# F([1-9][0-9]{0,2}) was deleted\b")


class UnknownFactError(Exception):
    """There is no fact with this ID."""

    def __init__(self) -> None:
        super().__init__("there is no such fact")


def save_contact(contact: Contact, file: Path) -> None:
    """Without a file, this makes one that has no facts yet.

    Raises ``MeError`` if the rest of your file has a mistake, or ``NotSavedError``.
    """
    document = _document(file) if file.exists() else tomlkit.document()
    if not isinstance(document.get("contact"), MutableMapping):
        document["contact"] = tomlkit.table()
    table = cast(_AnyTable, document["contact"])
    for field, value in contact.model_dump().items():
        if table.get(field) != value:  # otherwise it stays exactly as you have typed it
            table[field] = value
    _replace(file, tomlkit.dumps(document), contact, None)


def add_new_facts(facts: Sequence[tuple[Place, str]], file: Path) -> list[str]:
    """Answers with one ID for each. What is a fact already keeps its ID.

    So the same sentences twice add nothing, for example if the PC has stopped after
    they were written. Raises the errors of ``add_facts``.
    """
    old = load_facts(file)
    ids = {(old.places[fact_id], text): fact_id for fact_id, text in old.texts.items()}
    new = [fact for fact in dict.fromkeys(facts) if fact not in ids]
    if new:
        ids |= zip(new, add_facts(new, file), strict=True)
    return [ids[fact] for fact in facts]


def add_facts(facts: Sequence[tuple[Place, str]], file: Path) -> list[str]:
    """Answers with the new IDs. They go on after the highest one that was ever there,
    because a saved letter names its facts by ID.

    Raises ``MeError``, its ``TooManyFactsError`` or ``NotSavedError``. Then your file
    is as it was.
    """
    facts = [(place, text.strip()) for place, text in facts]  # load_facts does it too
    contact = load_contact(file)
    texts, places = load_facts(file)
    if len(texts) + len(facts) > MAX_FACTS:
        raise TooManyFactsError(f"{file}: more than {MAX_FACTS} facts")
    document = _document(file)
    if "facts" not in document:
        document["facts"] = tomlkit.table(is_super_table=True)
    highest = _highest_number(file, texts)
    ids = [f"F{highest + number}" for number in range(1, len(facts) + 1)]
    for fact_id, (place, text) in zip(ids, facts, strict=True):
        _put(_table_of(place, cast(_AnyTable, document["facts"])), fact_id, text)
    new = dict(zip(ids, facts, strict=True))
    expected = Facts(
        texts | {fact_id: text for fact_id, (_, text) in new.items()},
        places | {fact_id: place for fact_id, (place, _) in new.items()},
    )
    _replace(file, tomlkit.dumps(document), contact, expected)
    return ids


def change_fact(fact_id: str, place: Place, text: str, file: Path) -> None:
    """Corrects a fact. It keeps its ID, because it is still the same one.

    With another place it moves to the table of that place. Raises
    ``UnknownFactError``, ``MeError`` or ``NotSavedError``. Then your file is as it was.
    """
    text = text.strip()  # load_facts does it too
    old = load_facts(file)
    if fact_id not in old.texts:
        raise UnknownFactError
    contact = load_contact(file)
    document = _document(file)
    facts = cast(_AnyTable, document["facts"])
    table = _table_with(fact_id, facts)
    if old.places[fact_id] == place:
        # The same text stays exactly as you have typed it, for example in two lines.
        if old.texts[fact_id] != text:
            table[fact_id] = text
    else:
        comment = cast(Item, table[fact_id]).trivia.comment  # the one behind it
        del table[fact_id]
        new_table = _table_of(place, facts)
        _put(new_table, fact_id, text)
        if comment and isinstance(new_table, Table):  # {...} can't hold a comment
            cast(Item, new_table[fact_id]).comment(comment)
    expected = Facts(old.texts | {fact_id: text}, old.places | {fact_id: place})
    _replace(file, tomlkit.dumps(document), contact, expected)


def delete_fact(fact_id: str, file: Path) -> None:
    """No new fact ever gets its ID. Raises the errors of ``change_fact``."""
    texts, places = load_facts(file)
    if fact_id not in texts:
        raise UnknownFactError
    contact = load_contact(file)
    document = _document(file)
    # An empty table stays. For tomlkit, a comment above the next [table] still belongs
    # to this one, so your comment would be deleted too.
    del _table_with(fact_id, cast(_AnyTable, document["facts"]))[fact_id]
    new_text = tomlkit.dumps(document)
    if int(fact_id[1:]) == _highest_number(file, texts):
        # Otherwise nothing shows that this ID was there. The next new fact would get
        # it, and a saved letter that names it would show the wrong fact.
        # Not with tomlkit: if the last line of your file has no end, it writes the
        # comment into that line, and there _DELETED doesn't find it.
        end = "" if new_text.endswith("\n") else "\n"
        new_text += f"{end}# {fact_id} was deleted\n"
    del texts[fact_id], places[fact_id]
    _replace(file, new_text, contact, Facts(texts, places))


def _highest_number(file: Path, texts: dict[str, str]) -> int:
    """Of all facts, also of the deleted ones. 0 if there was never one."""
    deleted = _DELETED.findall(read_text(file))
    return max(map(int, [*(fact_id[1:] for fact_id in texts), *deleted]), default=0)


def _document(file: Path) -> tomlkit.TOMLDocument:
    """Raises ``MeError``. tomlkit has errors of its own, and they can quote a key."""
    text = read_text(file)
    parse_toml(file, text)
    return tomlkit.parse(text)


def _table_of(place: Place, facts: _AnyTable) -> _AnyTable:
    name = _TABLES[place.kind]
    if place.kind != "work":
        return _sub_table(facts, name)
    return _sub_table(_sub_table(facts, name, is_super=True), place.employer)


def _table_with(fact_id: str, facts: _AnyTable) -> _AnyTable:
    """The table that holds this fact.

    Not ``_table_of`` its place: a ``Place`` drops the spaces around an employer, but
    the name in your file can have some.
    """
    work = cast(_AnyTable, facts.get("work", {}))
    others = [facts[name] for name in facts if name != "work"]
    tables = cast(list[_AnyTable], [*(work[name] for name in work), *others])
    return next(table for table in tables if fact_id in table)


def _sub_table(parent: _AnyTable, name: str, *, is_super: bool = False) -> _AnyTable:
    """``is_super``: it only holds other tables, so it needs no line of its own."""
    if name not in parent:
        # {...} in one line can only hold tables of the same kind.
        is_inline = isinstance(parent, InlineTable)
        parent[name] = tomlkit.inline_table() if is_inline else tomlkit.table(is_super)
    return cast(_AnyTable, parent[name])


def _put(table: _AnyTable, fact_id: str, text: str) -> None:
    """After the last fact of the table.

    For tomlkit, a comment above the next [table] still belongs to this one. The new
    fact would come below it.
    """
    if not isinstance(table, Table):
        table[fact_id] = text
        return
    lines = table.value.body
    # Only a fact has a key. An empty line and a comment have none.
    last = max((i for i, (key, _) in enumerate(lines) if key is not None), default=-1)
    # A comment right below the last fact is about that fact.
    after = range(last + 1, len(lines))
    end = next((i for i in after if not isinstance(lines[i][1], Comment)), len(lines))
    rest = lines[end:]
    del lines[end:]
    table[fact_id] = text
    lines.extend(rest)


def _replace(file: Path, new_text: str, contact: Contact, facts: Facts | None) -> None:
    """Only if the new file can be read and has what it should have."""

    def check(new: Path) -> None:
        try:
            found = load_facts(new)
            is_right = load_contact(new) == contact and facts in (None, found)
        except MeError as exc:
            # You know only the name of the real file.
            raise MeError(str(exc).replace(str(new), str(file))) from None
        if not is_right:
            raise MeError(f"{file}: the app can't write into this form of the file")

    write_text(file, new_text, "your me.toml", check)
