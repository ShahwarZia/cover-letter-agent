"""A letter that you have changed: which paragraph of the writer is behind each text."""

import re
from collections.abc import Iterable, Mapping, Sequence
from difflib import SequenceMatcher
from typing import NamedTuple

from cover_letter_agent.writer.types import Paragraph

_RUN = 3  # words in a row. Single ones like "ich habe" stand in every paragraph.


class Before(NamedTuple):
    """What the writer had written where you have typed. Empty for a new paragraph."""

    text: str
    facts: tuple[str, ...]  # all that the writer named there


def find_written(
    text: str, written: Sequence[Paragraph], facts: Mapping[str, str]
) -> tuple[Paragraph, Before | None]:
    """``text`` with the facts of the writer, and what it was before you changed it.

    That is None if you haven't changed it. ``facts`` are the texts of yours by ID.

    You can split, join and move paragraphs, so the words decide and not the place. If
    you delete the sentence about a fact, the fact goes too.
    """
    for paragraph in written:
        if _is_same(text, paragraph.text):
            return Paragraph(facts=paragraph.facts, text=text), None
    sources = [paragraph for paragraph in written if _is_from(text, paragraph.text)]
    kept = (
        fact_id
        for paragraph in sources
        for fact_id in paragraph.facts
        if _is_still_there(facts.get(fact_id, ""), paragraph.text, text)
    )
    before = Before(
        "\n\n".join(paragraph.text for paragraph in sources),
        _each_once(fact_id for paragraph in sources for fact_id in paragraph.facts),
    )
    return Paragraph(facts=_each_once(kept), text=text), before


def main_words(text: str) -> set[str]:
    """Without the short ones like "mit", and only the start: "baue" and "bauen"."""
    return {word[:6] for word in words_of(text) if len(word) > 3}


def _is_same(text: str, written: str) -> bool:
    """The first letter can be small or a capital: after the salutation it is small.

    A run of older code saved the paragraphs as the writer gave them.
    """
    return text[1:] == written[1:] and text[:1].casefold() == written[:1].casefold()


def _is_from(text: str, written: str) -> bool:
    """Most of it was written there, or half of what was written there is in it."""
    new, old = words_of(text), words_of(written)
    blocks = SequenceMatcher(None, old, new, autojunk=False).get_matching_blocks()
    shared = sum(block.size for block in blocks if block.size >= _RUN)
    return shared > 0 and (shared >= 0.7 * len(new) or shared >= 0.5 * len(old))


def _is_still_there(fact: str, written: str, text: str) -> bool:
    before = main_words(fact) & main_words(written)
    now = main_words(fact) & main_words(text)
    # A paragraph can also say a fact in other words. Then nothing shows if it's gone.
    return not before or 2 * len(now) >= len(before)


def words_of(text: str) -> list[str]:
    """Whole words, small letters: "Master" is not the start of "Masterarbeit"."""
    return re.findall(r"\w+", text.casefold())


def _each_once(ids: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(ids))
