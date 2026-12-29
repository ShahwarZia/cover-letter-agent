"""The names of companies in a text."""

import re
from collections.abc import Iterable
from functools import lru_cache

from job_match_agent.text import normalize, phrase_pattern

_CITY_OR_LEGAL_FORM = re.compile(
    r"[,(]|\s(?:g?GmbH|mbH|AG|KG|KGaA|OHG|GbR|SE|UG|eG|e\. ?V|e\. ?K|Inc|Ltd|LLC)\b",
    re.IGNORECASE,
)


def short_name(company: str) -> str:
    """As a letter writes it: "Muster Web" for "Muster Web GmbH, Berlin"."""
    return _CITY_OR_LEGAL_FORM.split(company, maxsplit=1)[0].strip() or company


# The search for facts asks the same many times. Without this and the other caches in
# claims/, the check of one edited letter takes minutes with 60 facts.
@lru_cache(maxsize=20_000)
def has_name(text: str, name: str) -> bool:
    """An ad can come without the name of a company. No text has that one."""
    return name != "" and phrase_pattern(name).search(normalize(text)) is not None


def without_names(text: str, names: Iterable[str]) -> str:
    """Because "BMW" looks like a technology, and "1&1" like two numbers."""
    for name in filter(None, names):
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " ", text, flags=re.I)
    return text
