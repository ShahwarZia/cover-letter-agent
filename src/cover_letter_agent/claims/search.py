"""Finds the facts behind the names and numbers that you have typed yourself."""

from collections.abc import Collection, Iterable, Iterator, Sequence

from cover_letter_agent.claims.compare import Comparison, Found
from cover_letter_agent.claims.edited import Before, main_words
from cover_letter_agent.claims.names import has_name
from cover_letter_agent.claims.technologies import shows
from cover_letter_agent.claims.times import dates_with_month, lengths
from cover_letter_agent.writer.types import Paragraph

# A fact has to show these. So one that is missing can be added.
_SHOWN_BY_A_FACT = ("technology", "number", "date", "time", "company", "degree")


def search_facts(
    comparison: Comparison, paragraph: Paragraph, before: Before, *, is_first: bool
) -> tuple[Paragraph, list[Found]]:
    """``paragraph`` with the facts that show your words, and what no fact shows."""
    return _Search(comparison, paragraph, before, is_first=is_first).run()


class _Search:
    def __init__(
        self,
        comparison: Comparison,
        paragraph: Paragraph,
        before: Before,
        *,
        is_first: bool,
    ) -> None:
        self._comparison = comparison
        self._paragraph = paragraph
        self._before = before
        self._is_first = is_first
        # What the writer got wrong stays wrong. Otherwise a mistake of the writer
        # would look right after you have only corrected a comma.
        written = paragraph.model_copy(
            update={"text": before.text, "facts": before.facts}
        )
        self._not_yours = {claim.words for claim in self._missing(written)}

    def run(self) -> tuple[Paragraph, list[Found]]:
        paragraph = self._paragraph
        # From before the search: a found fact with "gebaut" doesn't show that you have
        # built the thing alone that another fact calls "mitentwickelt".
        parts = [c for c in self._claims(paragraph) if c.kind == "part"]
        # Each round adds a fact, so the range never runs out.
        for _ in range(len(self._comparison.facts)):  # pragma: no branch
            fact_ids = self._best(paragraph)
            if not fact_ids:
                break
            paragraph = _plus(paragraph, fact_ids)
        paragraph = self._with_the_technology(paragraph)
        rest = [c for c in self._claims(paragraph) if not (parts and c.kind == "part")]
        return paragraph, [
            say_where(self._comparison, claim, self._not_yours)
            for claim in [*parts, *rest]
        ]

    def _with_the_technology(self, paragraph: Paragraph) -> Paragraph:
        """For "Bei Beispiel Daten ... mit MySQL" also the fact there that has MySQL.

        Any fact of a named company is enough for the check, so MySQL is never missing.
        But next to your sentence you want to read about MySQL. Only for the sentences
        that you have typed.
        """
        written = {s for s, _, _ in self._comparison.at_companies(self._before.text)}
        for sentence, company, technology in self._comparison.at_companies(
            paragraph.text
        ):
            naming = [
                fact
                for fact in self._comparison.facts.values()
                if fact.kind == "work"
                and fact.place == company
                and shows(fact.text, technology)
            ]
            there = any(fact.fact_id in paragraph.facts for fact in naming)
            if sentence in written or there or not naming:
                continue
            words = main_words(sentence)
            best = max(naming, key=lambda fact: len(words & main_words(fact.text)))
            paragraph = _plus(paragraph, [best.fact_id])
        return paragraph

    def _best(self, paragraph: Paragraph) -> list[str]:
        """The facts to add, or none.

        They show something that is missing. If several do, those win that leave the
        least missing, and then those that share the most words with the paragraph.
        """
        missing = self._missing(paragraph)
        yours = [c for c in missing if c.words not in self._not_yours]
        now = {c.words for c in missing}
        # The check looks at the month only once it knows the year. So "Juni 2027" can
        # be missing after a fact has shown the 2027, and that is no new problem.
        now |= {d for d in dates_with_month(paragraph.text) if d[-4:] in now}
        places = self._places(paragraph)
        text = main_words(paragraph.text)
        fits: list[tuple[int, int, int, list[str]]] = []
        for number, ids in enumerate(self._candidates(paragraph, yours)):
            if not self._may_add(paragraph, ids):
                continue
            with_them = _plus(paragraph, ids)
            rest = {c.words for c in self._missing(with_them)}
            worse = self._places(with_them) - places
            # "Names only one of its two companies" is the right problem if your text
            # names the company of the new fact. Any other new one speaks against it.
            if rest < now and (
                not worse
                or (
                    all(c.kind == "one_company" for c in worse)
                    and self._are_named(self._companies(ids, paragraph.text), paragraph)
                )
            ):
                shared = len(text & main_words(self._comparison.facts[ids[0]].text))
                fits.append((len(rest), -shared, number, ids))
        return min(fits)[3] if fits else []

    def _candidates(
        self, paragraph: Paragraph, yours: Sequence[Found]
    ) -> Iterator[list[str]]:
        """Also with all jobs, because "sieben Jahre" can be the time of two of them."""
        jobs = [i for i in self._comparison.jobs() if i not in paragraph.facts]
        if jobs and any(claim.kind == "time" for claim in yours):
            yield jobs
        for fact_id, fact in self._comparison.facts.items():
            if fact_id not in paragraph.facts and any(
                self._comparison.shows(fact, claim) for claim in yours
            ):
                yield [fact_id]
                if lengths(paragraph.text):
                    yield [fact_id, *(i for i in jobs if i != fact_id)]

    def _may_add(self, paragraph: Paragraph, fact_ids: Sequence[str]) -> bool:
        """Never a second company that your text doesn't name.

        Otherwise the work for one company would sound like work for the other one.
        """
        has = self._companies(paragraph.facts, paragraph.text)
        new = self._companies(fact_ids, paragraph.text) - has
        return (not has and len(new) <= 1) or self._are_named(new, paragraph)

    def _companies(self, fact_ids: Iterable[str], text: str) -> set[str]:
        """Where the facts are from, if that is a job.

        If the text has a length of time, the facts with the dates of a job don't
        count: the time can come from several jobs.
        """
        skip = set(self._comparison.jobs()) if lengths(text) else set()
        facts = self._comparison.facts
        return {
            facts[i].place
            for i in fact_ids
            if i in facts and i not in skip and facts[i].kind == "work"
        }

    def _are_named(self, companies: set[str], paragraph: Paragraph) -> bool:
        return all(has_name(paragraph.text, company) for company in companies)

    def _claims(self, paragraph: Paragraph) -> Iterator[Found]:
        return self._comparison.claims(
            paragraph, is_first=self._is_first, is_yours=True
        )

    def _missing(self, paragraph: Paragraph) -> list[Found]:
        return [c for c in self._claims(paragraph) if c.kind in _SHOWN_BY_A_FACT]

    def _places(self, paragraph: Paragraph) -> set[Found]:
        kinds = ("place", "one_company")
        return {c for c in self._claims(paragraph) if c.kind in kinds}


def say_where(
    comparison: Comparison, claim: Found, not_yours: Collection[str] = ()
) -> Found:
    """For your own words, the reason says where else they stand."""
    words = claim.words
    if claim.kind not in _SHOWN_BY_A_FACT or words in not_yours:
        return claim
    others = [f for f in comparison.facts.values() if comparison.shows(f, claim)]
    ids = ", ".join(fact.fact_id for fact in others)
    places = " and ".join(dict.fromkeys(fact.place for fact in others))
    where = f"is only in {ids} ({places})" if others else "is in none of your facts"
    return claim._replace(reason=f'"{words}" {where}')


def _plus(paragraph: Paragraph, fact_ids: Sequence[str]) -> Paragraph:
    return paragraph.model_copy(update={"facts": (*paragraph.facts, *fact_ids)})
