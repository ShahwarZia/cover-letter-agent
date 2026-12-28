"""Checks a whole letter: what stands behind each paragraph, and what no fact shows."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import NamedTuple

from pydantic import BaseModel, ConfigDict

from cover_letter_agent.claims.compare import Comparison, Found
from cover_letter_agent.claims.edited import Before, find_written
from cover_letter_agent.claims.search import say_where, search_facts
from cover_letter_agent.claims.sentences import split_sentences
from cover_letter_agent.claims.times import month_dates
from cover_letter_agent.claims.typed import id_for, yours
from cover_letter_agent.inputs.load import Inputs
from cover_letter_agent.letter import INVITATION, is_greeting
from cover_letter_agent.writer.types import Paragraph


class Claim(BaseModel):
    """Something that the letter says about you, but its facts don't show."""

    model_config = ConfigDict(frozen=True)

    paragraph: int  # 1 is the first one
    words: str  # as they stand in it. Empty if it is about the whole paragraph
    reason: str
    typed: bool = False  # you have typed it, so it is for you and for no writer

    def __str__(self) -> str:
        return f"paragraph {self.paragraph}: {self.reason}"


class Checked(NamedTuple):
    paragraphs: list[Paragraph]
    claims: list[Claim]
    typed: dict[str, str]  # all typed facts of this letter so far, by ID


def check_paragraphs(
    texts: Sequence[str],
    written: Sequence[Paragraph],
    inputs: Inputs,
    today: date,
    typed: Mapping[str, str] | None = None,
) -> Checked:
    """Each paragraph of the letter with its facts, and what no fact shows.

    The same for every text. Only one thing is different in a paragraph that you have
    changed since the writer has ``written`` it: a writer names its facts, but you just
    type. So for your own words the facts are searched here. A sentence of yours that
    no fact shows becomes a typed fact.

    It compares words. So it can't find a false claim without a name or a number, and
    sometimes it is wrong. That is why a problem never blocks an approval.
    """
    check = _Check(inputs, today, written, dict(typed or {}))
    paragraphs: list[Paragraph] = []
    claims: list[Claim] = []
    for number, text in enumerate(texts, start=1):
        is_greeting_line = number == len(texts) and is_greeting(text)
        paragraph, found = check.paragraph(
            text, is_first=number == 1, can_type=not is_greeting_line
        )
        paragraphs.append(paragraph)
        claims += [
            Claim(
                paragraph=number,
                words=_as_written(claim.words, text),
                reason=claim.reason,
                typed=is_yours,
            )
            for claim, is_yours in found
        ]
    return Checked(paragraphs, list(dict.fromkeys(claims)), check.typed)


@dataclass
class _Check:
    """One letter. ``typed`` grows with each new sentence of yours."""

    inputs: Inputs
    today: date
    written: Sequence[Paragraph]
    typed: dict[str, str]
    # Only your own facts: the search never takes a typed one. That would hide what
    # you should check.
    _facts: Comparison = field(init=False)

    def __post_init__(self) -> None:
        self._facts = Comparison(self.inputs, self.today)

    def paragraph(
        self, text: str, *, is_first: bool, can_type: bool
    ) -> tuple[Paragraph, list[tuple[Found, bool]]]:
        """The claims come with True if they are only about your typed sentences."""
        texts = {i: fact.text for i, fact in self._facts.facts.items()} | self.typed
        paragraph, before = find_written(text, self.written, texts)
        # A typed fact counts only while its names and numbers stand there.
        said = self._facts.says(text)
        typed_ids = [
            i
            for i in paragraph.facts
            if i in self.typed and self._facts.says(self.typed[i]) <= said
        ]
        real = self._without_typed(paragraph)
        if before is None:
            # Without "it names no fact" if it has named a typed one.
            only_typed = real != paragraph
            found = list(
                self._facts.claims(real, is_first=is_first, is_yours=only_typed)
            )
            full = real
        else:
            earlier = before._replace(
                facts=tuple(i for i in before.facts if i not in self.typed)
            )
            full, found = search_facts(self._facts, real, earlier, is_first=is_first)
            if can_type:
                typed_ids += self._type(text, earlier, found, is_first=is_first)
        ids = tuple(dict.fromkeys(typed_ids))
        result = full.model_copy(update={"facts": (*full.facts, *ids)})
        if not ids:
            return result, [(claim, False) for claim in found]

        # Once more with the typed facts. What is still wrong is the writer's mistake,
        # and the rest is about your own words.
        both = Comparison(self.inputs, self.today, {i: self.typed[i] for i in ids})
        is_yours = before is not None or real != paragraph
        still = {
            _key(claim)
            for claim in both.claims(result, is_first=is_first, is_yours=is_yours)
        }
        # "entwickelt" again without the facts that the search has added: a found fact
        # with "gebaut" doesn't make it right.
        unsearched = real.model_copy(update={"facts": (*real.facts, *ids)})
        still |= {
            _key(claim)
            for claim in both.claims(unsearched, is_first=is_first, is_yours=is_yours)
            if claim.kind == "part"
        }
        claims: list[tuple[Found, bool]] = []
        for claim in found:
            if _key(claim) in still:
                claims.append((claim, False))
            else:
                claims.append((say_where(self._facts, claim), True))
        return result, claims

    def _type(
        self, text: str, before: Before, found: Sequence[Found], *, is_first: bool
    ) -> list[str]:
        """The IDs for your sentences that no fact shows."""
        # What the writer got wrong there isn't yours, also if you change the sentence.
        theirs: set[str] = set()
        if before.text:
            paragraph = Paragraph(facts=before.facts, text=before.text)
            theirs = {
                claim.words
                for claim in self._facts.claims(
                    paragraph, is_first=is_first, is_yours=True
                )
            }
        wrong = [c.words for c in found if c.words and c.words not in theirs]
        # A writer that has kept your sentence hasn't made it its own.
        mine = set(self.typed.values())
        writers = {
            sentence
            for paragraph in self.written
            for sentence in split_sentences(paragraph.text)
            if sentence not in mine
        }
        ids = []
        for sentence, is_new in yours(text, before.text, {*writers, INVITATION}):
            if (
                sentence in mine
                or any(words in sentence for words in wrong)
                or (is_new and not self._is_shown(sentence))
            ):
                fact_id = id_for(sentence, self.typed)
                self.typed[fact_id] = sentence
                ids.append(fact_id)
        return ids

    def _is_shown(self, sentence: str) -> bool:
        """A fact shows it. "Vielen Dank" has nothing to compare, so no fact does.

        For a date with a month, a fact needs the same month and year: "Mai 2027"
        doesn't show that you can start in June 2027.
        """
        facts = self._facts.facts.values()
        if not month_dates(sentence) <= {d for f in facts for d in month_dates(f.text)}:
            return False
        alone = Paragraph(facts=(), text=sentence)
        nothing = Before("", ())
        paragraph, found = search_facts(self._facts, alone, nothing, is_first=False)
        return bool(paragraph.facts) and not found

    def _without_typed(self, paragraph: Paragraph) -> Paragraph:
        facts = tuple(i for i in paragraph.facts if i not in self.typed)
        return paragraph.model_copy(update={"facts": facts})


def real_gaps(gaps: Sequence[str], inputs: Inputs, today: date) -> list[str]:
    """Without what a fact shows after all. A writer often names such a technology."""
    comparison = Comparison(inputs, today)
    return [gap for gap in gaps if not comparison.is_shown(gap)]


def _key(claim: Found) -> tuple[str, str]:
    """The same claim can have another reason with more facts."""
    return claim.words or claim.reason, claim.kind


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
