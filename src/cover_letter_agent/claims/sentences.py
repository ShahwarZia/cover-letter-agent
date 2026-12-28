"""The sentences of a letter that can claim something about you."""

import re

from cover_letter_agent.claims.names import has_name
from cover_letter_agent.claims.times import MONTH_NAME, lengths

# The next sentence starts with a capital letter. "z. B. Vue" is no end of a sentence,
# and "ab dem 1. April" is none either. But "Ich nutze Vue 3. Außerdem" has one.
_END = re.compile(
    r"(?<=[.!?])(?<![\s.(][^\W\d]\.)"
    rf"(?!(?:(?<=\b\d\.)|(?<=\b\d\d\.))\s+{MONTH_NAME})"
    r'\s+(?=[A-ZÄÖÜ„"])'
)

_ABOUT_ME = re.compile(r"\b(?:ich|mein(?:e[mnrs]?)?|wir)\b", re.IGNORECASE)
# At the start of a sentence, "Sie" can also be the app that you built: "Sie läuft
# mit Vue." There it means the company only if the verb is plural: "Sie suchen".
_YOU = re.compile(
    r"\WSie\b|^Sie (?:\w*(?:en|ern|eln)|tun|sind)\b|\bIhr(?:e[mnrs]?)?\b|\bIhnen\b"
)
# "ich möchte", "würde ich" and the "ich" in "was ich bei Ihnen lernen möchte"
_WISH = re.compile(
    r"\bich (?:möchte|würde)\b|\b(?:möchte|würde) ich\b"
    r"|\bich\b(?=[^,;]* (?:möchte|würde)(?:[,;.!?]|$))",
    re.IGNORECASE,
)
# In "Ich möchte zu Ihnen und kann React", the claim has no "ich" of its own.
_CAN_OR_HAVE = re.compile(r"\b(?:habe|hatte|war|kann|kenne)\b", re.IGNORECASE)


def split_sentences(text: str) -> list[str]:
    """Each one in one line."""
    return [" ".join(part.split()) for part in _END.split(text) if part.strip()]


def claims_in(text: str, company: str) -> list[str]:
    """Leaves out what is only about the company of the ad, and the wishes."""
    return [
        sentence
        for sentence in split_sentences(text)
        if not _is_about(company, sentence) and not _is_a_wish(sentence)
    ]


def _is_about(company: str, sentence: str) -> bool:
    names_it = _YOU.search(sentence) is not None or has_name(sentence, company)
    return names_it and not _ABOUT_ME.search(sentence)


def _is_a_wish(sentence: str) -> bool:
    """Only if the rest of the sentence says nothing about you.

    "Meine Erfahrung mit Vue möchte ich bei Ihnen nutzen" is a wish and a claim.
    """
    rest, wishes = _WISH.subn("", sentence)
    claims = _ABOUT_ME.search(rest) or _CAN_OR_HAVE.search(rest) or lengths(rest)
    return wishes > 0 and not claims
