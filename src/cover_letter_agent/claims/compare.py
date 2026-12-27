"""Compares each paragraph of a letter with the facts that it names."""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from typing import NamedTuple

from job_match_agent.text import normalize
from pydantic import BaseModel, ConfigDict

from cover_letter_agent.claims.names import has_name, short_name, without_names
from cover_letter_agent.claims.sentences import claims_in
from cover_letter_agent.claims.technologies import Technologies, shows
from cover_letter_agent.claims.times import lengths, lengths_shown, numbers
from cover_letter_agent.inputs.load import Inputs
from cover_letter_agent.inputs.me import Place
from cover_letter_agent.writer.prompt import LANGUAGES_ID, all_facts
from cover_letter_agent.writer.types import Paragraph

_YEAR = re.compile(r"\b(?:19|20)\d\d\b")
# "eigenen" and "Eigenprojekt". But "eigenständig" says how you worked, not for whom.
_OWN_PROJECT = re.compile(
    r"\beigen(?!tlich|ständig|verantwort|schaft|initiativ)|\bprivat|freizeit",
    re.IGNORECASE,
)
# "im Studium" and "aus meiner Bachelorarbeit". But "einen Bachelor" is no place.
_IN_MY_STUDIES = re.compile(
    r"\b(?:im|in|aus|während)(?: (?:de|m?eine)[rms])? "
    r"\w*(?:studi|bachelor|master|ausbildung)",
    re.IGNORECASE,
)
_DEVELOPED = re.compile(r"\bentwickelte?\b", re.IGNORECASE)  # not "mitentwickelt"
_TOGETHER = re.compile(
    r"\b(?:wir|\w*teams?|gemeinsam|zusammen|kolleg\w*)\b", re.IGNORECASE
)
# In a fact: you did it alone.
_ALONE = re.compile(
    r"\b(?:entwickelt|gebaut|programmiert|umgesetzt|geschrieben|erstellt)\b",
    re.IGNORECASE,
)


class Claim(BaseModel):
    """Something that the letter says about you, but its facts don't show."""

    model_config = ConfigDict(frozen=True)

    paragraph: int  # 1 is the first one
    words: str  # as they stand in it. Empty if it is about the whole paragraph
    reason: str

    def __str__(self) -> str:
        return f"paragraph {self.paragraph}: {self.reason}"


class _Found(NamedTuple):
    """A claim without the number of its paragraph."""

    words: str
    reason: str


def false_claims(
    paragraphs: Sequence[Paragraph], inputs: Inputs, today: date
) -> list[Claim]:
    """What the letter says about you, but its facts don't show.

    It compares words. So it can't find a false claim without a name or a number,
    and sometimes it is wrong. That is why a problem never blocks an approval.
    """
    comparison = _Comparison(inputs, today)
    claims = [
        Claim(
            paragraph=number,
            words=_as_written(found.words, paragraph.text),
            reason=found.reason,
        )
        for number, paragraph in enumerate(paragraphs, start=1)
        for found in comparison.claims(paragraph, is_first=number == 1)
    ]
    return list(dict.fromkeys(claims))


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


@dataclass(frozen=True)
class _Fact:
    fact_id: str
    text: str
    kind: str  # "work", "own_project", ... as in Place
    place: str  # as a problem calls it: "Muster Web", "own projects", ...


@dataclass(frozen=True)
class _Source:
    """The facts that have to show a claim, and what a problem calls them."""

    name: str
    facts: Sequence[_Fact]


class _Comparison:
    def __init__(self, inputs: Inputs, today: date) -> None:
        me = inputs.me
        self._facts = {
            fact_id: _to_fact(fact_id, text, me.places.get(fact_id))
            for fact_id, text in all_facts(me.facts, inputs.profile.languages).items()
        }
        self._employers = {f.place for f in self._facts.values() if f.kind == "work"}
        self._company = short_name(inputs.job.employer)
        skills = inputs.profile.skills
        # Like a fact, but without a place. So it never shows where or how long.
        self._skills = _Fact("", ", ".join(skills), kind="skills", place="skills")
        self._technologies = Technologies(me.facts.values(), skills)
        self._today = today

    def claims(self, paragraph: Paragraph, *, is_first: bool) -> Iterator[_Found]:
        ids = dict.fromkeys(paragraph.facts)
        if not ids:
            yield _Found("", "it names no fact")
        for fact_id in ids:
            if fact_id not in self._facts:
                yield _Found("", f"there is no fact {fact_id}")
        facts = [self._facts[fact_id] for fact_id in ids if fact_id in self._facts]
        if not facts:
            return  # there is nothing to compare the text with
        yield from self._wrong_employer(paragraph.text, facts)
        yield from _hidden_own_project(paragraph.text, facts)
        for sentence in claims_in(paragraph.text, self._company):
            yield from self._more_than_a_part(sentence, facts)
            yield from self._not_shown(sentence, facts, is_first=is_first)

    def _wrong_employer(self, text: str, facts: Sequence[_Fact]) -> Iterator[_Found]:
        """A paragraph names all employers of its facts or none, and no other one.

        If it names only one, the work for the other sounds like work for this one.
        """
        jobs = [fact for fact in facts if fact.kind == "work"]
        named = self._employers_in(text)
        in_facts = {fact.place for fact in jobs}.union(
            *(self._employers_in(fact.text) for fact in facts)
        )
        if wrong := named - in_facts:
            # One claim for each, so that each name can be underlined.
            for name in sorted(wrong):
                yield _Found(name, f"it names {name}, but no fact from there")
        elif named:
            for fact in jobs:
                if fact.place not in named:
                    yield _Found(
                        "",
                        f"it uses {fact.fact_id} from {fact.place}, but names only "
                        f"{' and '.join(sorted(named))}",
                    )

    def _more_than_a_part(
        self, sentence: str, facts: Sequence[_Fact]
    ) -> Iterator[_Found]:
        """You developed it with others, but it sounds as if you did it alone."""
        if _OWN_PROJECT.search(sentence):
            facts = [fact for fact in facts if fact.kind == "own_project"]
        elif employers := self._employers_in(sentence):
            facts = [fact for fact in facts if fact.place in employers]
        together = [f.fact_id for f in facts if "mitentwickelt" in f.text.casefold()]
        alone = any(_ALONE.search(fact.text) for fact in facts)
        developed = _DEVELOPED.search(sentence)
        if together and not alone and developed and not _TOGETHER.search(sentence):
            yield _Found(
                developed.group(),
                'it says "entwickelt", but the fact says "mitentwickelt" '
                f"({', '.join(together)})",
            )

    def _sources(
        self, sentence: str, facts: Sequence[_Fact], *, is_first: bool
    ) -> tuple[_Source, _Source]:
        """The facts for the technologies of a sentence, and those for its numbers."""
        employers = self._employers_in(sentence)
        # For numbers, because a date often stands in another fact of the same job.
        same_places = self._of([*dict.fromkeys(fact.place for fact in facts)])
        if is_first:
            # It says what draws you to the job, and that can be anything you know.
            # But not if it says where, when or how long you worked with it.
            if employers or _YEAR.search(sentence) or lengths(sentence):
                return same_places, same_places
            anything = [*self._facts.values(), self._skills]
            return _Source("any fact or skill", anything), same_places
        if len(employers) == 1 and not _starts_elsewhere(sentence, *employers):
            # "Bei A habe ich mit MySQL gearbeitet" is false if only B has MySQL.
            places = [*employers]
            if _OWN_PROJECT.search(sentence):
                places.append("own projects")
            if any(fact.kind == "about_me" for fact in facts):
                places.append("about_me")  # no real place, so it can be from here
            this_job = self._of(places)
            return this_job, this_job
        return _Source(", ".join(fact.fact_id for fact in facts), facts), same_places

    def _not_shown(
        self, sentence: str, facts: Sequence[_Fact], *, is_first: bool
    ) -> Iterator[_Found]:
        for_technologies, for_numbers = self._sources(
            sentence, facts, is_first=is_first
        )
        text = without_names(sentence, {*self._employers, self._company})
        technologies, rest = self._technologies.take_out(text)
        for technology in technologies:
            if not any(shows(fact.text, technology) for fact in for_technologies.facts):
                reason = f"{technology} is not in {for_technologies.name}"
                yield _Found(technology, reason)

        for_times = self._for_times(
            sentence, technologies, for_numbers, is_first=is_first
        )
        for about, source in for_times.items():
            shown_lengths = lengths_shown(
                [fact.text for fact in source.facts],
                [fact.text for fact in source.facts if fact.kind == "work"],
                self._today,
            )
            for words, length in lengths(text).items():
                if length not in shown_lengths:
                    reason = f'"{words}"{about} doesn\'t follow from {source.name}'
                    yield _Found(words, reason)

        for words, number in numbers(rest).items():
            if not _has_number(for_numbers, number):
                reason = f"the number {number} is not in {for_numbers.name}"
                yield _Found(words, reason)
            elif _YEAR.fullmatch(number):
                for about, source in for_times.items():
                    if not _has_number(source, number):
                        reason = f"the number {number}{about} is not in {source.name}"
                        yield _Found(words, reason)

    def _for_times(
        self,
        sentence: str,
        technologies: Sequence[str],
        for_numbers: _Source,
        *,
        is_first: bool,
    ) -> dict[str, _Source]:
        """What has to show a year or a length of time. The key says what it is about.

        "vier Jahre mit Python" and "seit 2020 mit Python" are false if you spent this
        time in a job without Python. So for each technology only the places count that
        have it, unless the sentence itself names its place.
        """
        if self._employers_in(sentence):
            return {"": for_numbers}
        by_technology = {
            f" with {technology}": self._of(places)
            for technology in technologies
            if (places := self._places_with(technology, sentence, for_numbers.facts))
        }
        if by_technology and not _OWN_PROJECT.search(sentence):
            return by_technology
        if is_first and not by_technology:
            # "vier Jahre Berufserfahrung" is the time of all your jobs, even if the
            # paragraph names only one of them.
            jobs = [fact for fact in self._facts.values() if fact.kind == "work"]
            return {"": _Source(for_numbers.name, [*for_numbers.facts, *jobs])}
        return {"": for_numbers}

    def _places_with(
        self, technology: str, sentence: str, facts: Sequence[_Fact]
    ) -> list[str]:
        """Where you used it. Empty if the sentence says that it was in your studies.

        The studies count only if you used it nowhere else, and only if it is surely a
        technology. In "ein Bachelor von der FHX" it is a school.
        """
        places = [*dict.fromkeys(f.place for f in facts if shows(f.text, technology))]
        if "education" in places:
            if _IN_MY_STUDIES.search(sentence):
                return []
            if len(places) > 1 or not self._technologies.is_sure(technology):
                places.remove("education")
        return places

    def _of(self, places: Sequence[str]) -> _Source:
        """Their facts, and those without an employer that name one of them."""
        return _Source(
            f"any fact of {' or '.join(places)}",
            [
                fact
                for fact in self._facts.values()
                if fact.place in places
                or (fact.kind != "work" and self._employers_in(fact.text) & {*places})
            ],
        )

    def _employers_in(self, text: str) -> set[str]:
        return {employer for employer in self._employers if has_name(text, employer)}


def _to_fact(fact_id: str, text: str, place: Place | None) -> _Fact:
    if place is None:
        # The second case is a run from before facts had a place.
        name = "languages" if fact_id == LANGUAGES_ID else "an unknown place"
        return _Fact(fact_id, text, kind=name, place=name)
    if place.kind == "work":
        name = short_name(place.employer)
    else:
        name = "own projects" if place.kind == "own_project" else place.kind
    return _Fact(fact_id, text, place.kind, name)


def _has_number(source: _Source, number: str) -> bool:
    return any(number in numbers(fact.text).values() for fact in source.facts)


def _starts_elsewhere(sentence: str, employer: str) -> bool:
    """Because "Dort war ich bis 2023, danach bei A" is about two employers."""
    before_the_name = normalize(sentence).split(normalize(employer))[0]
    return re.search(r"\bdort\b", before_the_name) is not None


def _hidden_own_project(text: str, facts: Sequence[_Fact]) -> Iterator[_Found]:
    projects = [fact.fact_id for fact in facts if fact.kind == "own_project"]
    if projects and not _OWN_PROJECT.search(text):
        reason = f"it uses an own project ({', '.join(projects)}), but doesn't say so"
        yield _Found("", reason)
