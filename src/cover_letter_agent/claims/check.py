"""Checks a whole letter: what stands behind each paragraph, and what no fact shows."""

import re
from collections.abc import Sequence
from datetime import date

from pydantic import BaseModel, ConfigDict

from cover_letter_agent.claims.compare import Comparison
from cover_letter_agent.claims.edited import find_written
from cover_letter_agent.claims.search import search_facts
from cover_letter_agent.inputs.load import Inputs
from cover_letter_agent.writer.types import Paragraph


class Claim(BaseModel):
    """Something that the letter says about you, but its facts don't show."""

    model_config = ConfigDict(frozen=True)

    paragraph: int  # 1 is the first one
    words: str  # as they stand in it. Empty if it is about the whole paragraph
    reason: str

    def __str__(self) -> str:
        return f"paragraph {self.paragraph}: {self.reason}"


def check_paragraphs(
    texts: Sequence[str], written: Sequence[Paragraph], inputs: Inputs, today: date
) -> tuple[list[Paragraph], list[Claim]]:
    """Each paragraph of the letter with its facts, and what no fact shows.

    The same for every text. Only one thing is different in a paragraph that you have
    changed since the writer has ``written`` it: a writer names its facts, but you just
    type. So for your own words the facts are searched here.

    It compares words. So it can't find a false claim without a name or a number, and
    sometimes it is wrong. That is why a problem never blocks an approval.
    """
    comparison = Comparison(inputs, today)
    facts = {fact_id: fact.text for fact_id, fact in comparison.facts.items()}
    paragraphs: list[Paragraph] = []
    claims: list[Claim] = []
    for number, text in enumerate(texts, start=1):
        is_first = number == 1
        paragraph, before = find_written(text, written, facts)
        if before is None:
            found = [*comparison.claims(paragraph, is_first=is_first)]
        else:
            paragraph, found = search_facts(
                comparison, paragraph, before, is_first=is_first
            )
        paragraphs.append(paragraph)
        claims += [
            Claim(
                paragraph=number,
                words=_as_written(claim.words, text),
                reason=claim.reason,
            )
            for claim in found
        ]
    return paragraphs, list(dict.fromkeys(claims))


def real_gaps(gaps: Sequence[str], inputs: Inputs, today: date) -> list[str]:
    """Without what a fact shows after all. A writer often names such a technology."""
    comparison = Comparison(inputs, today)
    return [gap for gap in gaps if not comparison.is_shown(gap)]


def _as_written(words: str, text: str) -> str:
    """The words exactly as they stand in the text, so that they can be underlined.

    The check reads a sentence without its line breaks, and finds a company in any
    spelling of capital letters. Empty if the words can't be found.
    """
    if not words:
        return ""
    pattern = r"\s+".join(map(re.escape, words.split()))
    found = re.search(pattern, text) or re.search(pattern, text, re.IGNORECASE)
    return found.group() if found else ""
