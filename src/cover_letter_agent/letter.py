"""The text of a letter: put together from its paragraphs, and taken apart again."""

import re
from collections.abc import Sequence

SALUTATION = "Sehr geehrte Damen und Herren,"
INVITATION = "Über eine Einladung zu einem Gespräch freue ich mich."
GREETING = "Mit freundlichen Grüßen"

# Words that never keep a capital letter after the comma of the salutation. Any
# other first word may be a noun, so there the writer decides.
_SMALL_WORDS = frozenset(
    "ab aktuell als am an auch auf aus bei beim da das dass dem den der derzeit die "
    "dort durch ein eine einem einen einer es für genau gerade gern ich im in mein "
    "meine meinem meinen meiner mit momentan nach neben schon seit so solche solchen "
    "über um und unter vom von vor während was wenn wie wo zu zuletzt zum zur "
    "zurzeit".split()
)


def letter_text(paragraphs: Sequence[str]) -> str:
    """The whole letter. It ends without a name: the export adds it."""
    return "\n\n".join(
        [SALUTATION, *as_in_letter(paragraphs), INVITATION, GREETING],
    )


def as_in_letter(paragraphs: Sequence[str]) -> list[str]:
    """The writer's paragraphs as they stand in the letter.

    After the comma of the salutation, the letter goes on with a small letter. A blank
    line would make two paragraphs out of one, so it becomes a line break.
    """
    first, *others = (re.sub(r"\n\s*\n", "\n", text.strip()) for text in paragraphs)
    return [_small_start(first), *(text[:1].upper() + text[1:] for text in others)]


def split_letter(text: str) -> tuple[str, list[str]]:
    """The salutation, or "" without one, and the paragraphs below it."""
    parts = [part.strip() for part in re.split(r"\n\s*\n", text.strip())]
    first = parts[0]
    is_salutation = first.endswith((",", "!")) or first.startswith("Sehr geehrte")
    if is_salutation and "\n" not in first:
        return first, parts[1:]
    return "", [part for part in parts if part]


def only_paragraphs(text: str) -> str:
    """The letter without the lines that ``letter_text`` adds.

    A writer gets it in this form. With the whole letter, a model could write
    these lines too, and then they would be there twice.
    """
    parts = re.split(r"\n\s*\n", text.strip())
    added = (SALUTATION, INVITATION, GREETING)
    return "\n\n".join(part for part in parts if part.strip() not in added)


def _small_start(text: str) -> str:
    word = re.match(r"\w+", text)
    if word and word.group().lower() in _SMALL_WORDS:
        return text[0].lower() + text[1:]
    return text
