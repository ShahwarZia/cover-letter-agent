"""The text of a letter: put together from its paragraphs, and taken apart again."""

import re
from collections.abc import Sequence
from typing import NamedTuple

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


# A changed invitation is still one: "Ich freue mich auf Ihre Antwort."
_INVITES = re.compile(
    r"einlad|gespräch|kennenlern|ihre (?:antwort|nachricht|rückmeldung)", re.IGNORECASE
)


_GREETS = re.compile(r"gr(?:u|ü|ue)(?:ß|ss)|hochachtungsvoll", re.IGNORECASE)


class Parts(NamedTuple):
    """A letter taken apart. What it doesn't have is empty."""

    salutation: str = ""
    body: tuple[str, ...] = ()  # the paragraphs that a writer writes
    invitation: str = ""
    greeting: str = ""


_NO_LETTER = Parts()  # before the first draft


def letter_text(paragraphs: Sequence[str], around: Parts = _NO_LETTER) -> str:
    """The whole letter. It ends without a name: the export adds it.

    ``around`` is the last letter: its salutation, invitation and greeting stay, so
    what you have changed there survives a send back.
    """
    salutation = around.salutation or SALUTATION
    return "\n\n".join(
        [
            salutation,
            *as_in_letter(paragraphs, salutation),
            around.invitation or INVITATION,
            around.greeting or GREETING,
        ],
    )


def as_in_letter(paragraphs: Sequence[str], salutation: str = "") -> list[str]:
    """The writer's paragraphs as they stand in the letter.

    After the comma of the salutation, the letter goes on with a small letter. A blank
    line would make two paragraphs out of one, so it becomes a line break.
    """
    first, *others = (re.sub(r"\n\s*\n", "\n", text.strip()) for text in paragraphs)
    if (salutation or SALUTATION).endswith(","):
        first = _small_start(first)
    else:  # "Hallo Frau Schmidt!" ends the sentence
        first = first[:1].upper() + first[1:]
    return [first, *(text[:1].upper() + text[1:] for text in others)]


def split_parts(text: str) -> Parts:
    if not text.strip():
        return Parts()
    salutation, paragraphs = split_letter(text)
    greeting = invitation = ""
    if paragraphs and is_greeting(paragraphs[-1]):
        greeting = paragraphs.pop()
    if paragraphs and _is_invitation(paragraphs[-1]):
        invitation = paragraphs.pop()
    return Parts(salutation, tuple(paragraphs), invitation, greeting)


def is_greeting(paragraph: str) -> bool:
    """A few words like "Viele Grüße aus Kiel"."""
    return len(paragraph.split()) <= 8 and _GREETS.search(paragraph) is not None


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
    return "\n\n".join(split_parts(text).body)


def _is_invitation(paragraph: str) -> bool:
    one_sentence = len(re.findall(r"[.!?](?:\s|$)", paragraph)) <= 1
    return paragraph == INVITATION or (
        one_sentence and _INVITES.search(paragraph) is not None
    )


def _small_start(text: str) -> str:
    word = re.match(r"\w+", text)
    if word and word.group().lower() in _SMALL_WORDS:
        return text[0].lower() + text[1:]
    return text
