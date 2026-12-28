"""The heading of a letter: the company with its address, and the subject.

``show`` prints it above the text, and the FILE of ``edit`` can change it:

    An: Muster AG
        10117 Berlin
    Betreff: Bewerbung als Full-Stack Entwickler
        Ihre Anzeige bei der Arbeitsagentur, Referenznummer 10000-1234567890-S
"""

import re
from collections.abc import Sequence
from itertools import batched

from cover_letter_agent.inputs.job import Job

RECIPIENT = "An:"
SUBJECT = "Betreff:"

# "(m/w/d)" and the other ways to say that a job is for everybody. The list comes from
# about 1,000 titles of real ads.
_LETTER = r"(?:[mwfdx]|div(?:\.|ers)?)"
_FOR_EVERYBODY = re.compile(
    rf"""\s*(?:
        [(\[]\s*(?:
            {_LETTER}(?:\s*[/|,.]\s*{_LETTER})+  # (m/w/d), (w|m|d), (f/m/div.)
            | gn\*?  # geschlechtsneutral
            | all\ genders?(?:\ welcome)?
            | alle\ geschlechter
        )\s*[)\]]
        | \b[mwfdx]/[mwfdx]/[mwfdx]\b  # without brackets
    )""",
    re.IGNORECASE | re.VERBOSE,
)


def new_recipient(job: Job) -> list[str]:
    """No line is empty, because an empty line ends the heading."""
    lines = [_one_line(part) for part in (job.employer, job.street, job.city)]
    return [line for line in lines if line]


def short_title(title: str) -> str:
    """Without "(m/w/d)" and its variants."""
    return _one_line(_FOR_EVERYBODY.sub("", title))


def new_subject(job: Job) -> list[str]:
    return [
        f"Bewerbung als {short_title(job.title)}",
        f"Ihre Anzeige bei der Arbeitsagentur, Referenznummer {job.ref}",
    ]


def _one_line(text: str) -> str:
    """Without the spaces at the ends and the double ones that some ads have."""
    return " ".join(text.split())


def heading_text(recipient: Sequence[str], subject: Sequence[str]) -> str:
    """As ``show`` prints it. ``split_heading`` reads it again."""
    return f"{_block(RECIPIENT, recipient)}\n{_block(SUBJECT, subject)}"


def _block(label: str, lines: Sequence[str]) -> str:
    """Without lines the label stays, so that you see where they go."""
    return f"{label} {'\n    '.join(lines)}".rstrip()


def split_heading(letter: str) -> tuple[dict[str, tuple[str, ...]], str]:
    """The lines of each label, and the text below the first empty line.

    A label that isn't there is not in the dict. Without a label in the first line,
    all of it is text.
    """
    if not letter.startswith((RECIPIENT, SUBJECT)):
        return {}, letter
    top, *text = re.split(r"\n\s*\n", letter, maxsplit=1)
    # The brackets in the pattern keep the labels, so this gives an empty text, "An:",
    # its lines, "Betreff:" and its lines.
    _, *parts = re.split(f"^({RECIPIENT}|{SUBJECT})", top, flags=re.MULTILINE)
    heading = {
        label: heading_lines(lines) for label, lines in batched(parts, 2, strict=True)
    }
    return heading, "".join(text)


def heading_lines(text: str) -> tuple[str, ...]:
    """The lines of one label. No line is empty, because that would end the heading."""
    return tuple(line.strip() for line in text.splitlines() if line.strip())
