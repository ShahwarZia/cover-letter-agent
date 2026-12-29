"""Compares one paragraph of a letter with its facts."""

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal, NamedTuple

from job_match_agent.text import normalize

from cover_letter_agent.claims.degrees import claimed_degrees, shows_degree
from cover_letter_agent.claims.names import has_name, short_name, without_names
from cover_letter_agent.claims.sentences import claims_in
from cover_letter_agent.claims.technologies import Technologies, shows
from cover_letter_agent.claims.times import (
    dates_with_month,
    has_end,
    has_period,
    lengths,
    lengths_shown,
    month_dates,
    numbers,
    without_months,
)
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
# "Zurzeit arbeite ich als ...", but not "... an einem eigenen Projekt"
_NOW = r"(?:zurzeit|zur zeit|derzeit|aktuell|momentan|im moment)"
_WORKS_NOW = re.compile(
    rf"\b(?:{_NOW} arbeite ich|ich arbeite {_NOW})(?= (?:als|bei|für)\b)",
    re.IGNORECASE,
)
# What can stand next to the technologies in a gap without asking for more.
_FILLER = frozenset(
    "erste erfahrung erfahrungen grundkenntnisse kenntnis kenntnisse im in mit sowie "
    "und von".split()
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


# "place": a fact is from somewhere else than the paragraph says. "one_company": the
# paragraph names only one of its two companies. "part": you did it with others.
type Kind = Literal[
    "technology",
    "number",
    "date",
    "time",
    "company",
    "degree",
    "place",
    "one_company",
    "part",
    "",
]


class Found(NamedTuple):
    """Something in a paragraph that its facts don't show."""

    words: str  # in the paragraph. Empty if it is about the whole paragraph
    reason: str
    kind: Kind = ""


@dataclass(frozen=True)
class Fact:
    fact_id: str
    text: str
    kind: str  # "work", "own_project", ... as in Place
    place: str  # as a problem calls it: "Muster Web", "own projects", ...


@dataclass(frozen=True)
class _Source:
    """The facts that have to show a claim, and what a problem calls them."""

    name: str
    facts: Sequence[Fact]


class Comparison:
    def __init__(
        self, inputs: Inputs, today: date, typed: Mapping[str, str] | None = None
    ) -> None:
        """``typed`` are the typed facts of the one paragraph that you compare."""
        me = inputs.me
        self._facts = {
            fact_id: _to_fact(fact_id, text, me.places.get(fact_id))
            for fact_id, text in all_facts(me.facts, inputs.profile.languages).items()
        }
        for fact_id, text in (typed or {}).items():
            self._facts[fact_id] = Fact(fact_id, text, "typed", "your own words")
        self._employers = {f.place for f in self._facts.values() if f.kind == "work"}
        self._company = short_name(inputs.job.employer)
        skills = inputs.profile.skills
        # Like a fact, but without a place. So it never shows where or how long.
        self._skills = Fact("", ", ".join(skills), kind="skills", place="skills")
        self._technologies = Technologies(me.facts.values(), skills)
        self._today = today

    @property
    def facts(self) -> Mapping[str, Fact]:
        return self._facts

    def claims(
        self, paragraph: Paragraph, *, is_first: bool, is_yours: bool = False
    ) -> Iterator[Found]:
        """With ``is_yours`` a paragraph without any fact is no problem by itself."""
        ids = dict.fromkeys(paragraph.facts)
        if not ids and not is_yours:
            yield Found("", "it names no fact")
        for fact_id in ids:
            if fact_id not in self._facts:
                yield Found("", f"there is no fact {fact_id}")
        facts = [self._facts[fact_id] for fact_id in ids if fact_id in self._facts]
        sentences = claims_in(paragraph.text, self._company)
        # These two look at all your facts, so also without one in the paragraph.
        for sentence in sentences:
            yield from self._no_such_degree(sentence)
            yield from self._job_has_ended(sentence)
        if not facts and not is_yours:
            return  # there is nothing to compare the text with
        yield from self._wrong_employer(paragraph.text, facts)
        yield from _hidden_own_project(paragraph.text, facts)
        for sentence in sentences:
            yield from self._more_than_a_part(sentence, facts)
            yield from self._not_shown(sentence, facts, is_first=is_first)

    def shows(self, fact: Fact, claim: Found) -> bool:
        """This fact alone has the words. It can still be from the wrong place."""
        if claim.kind == "technology":
            return shows(fact.text, claim.words)
        if claim.kind == "number":
            wanted = set(numbers(claim.words).values())
            return not wanted.isdisjoint(numbers(fact.text).values())
        if claim.kind == "date":
            return month_dates(claim.words) <= month_dates(fact.text)
        if claim.kind == "time":
            jobs = [fact.text] if fact.kind == "work" else []
            shown = lengths_shown([fact.text], jobs, self._today)
            return not shown.isdisjoint(lengths(claim.words).values())
        return claim.kind == "company" and fact.place == claim.words

    def is_shown(self, gap: str) -> bool:
        """It asks only for technologies, and your facts have each of them.

        "Fünf Jahre Berufserfahrung mit Python" asks for more than Python.
        """
        names, rest = self._technologies.take_out(gap)
        return (
            bool(names)
            and set(re.findall(r"\w+", rest.casefold())) <= _FILLER
            and all(
                any(shows(fact.text, name) for fact in self._facts.values())
                for name in names
            )
        )

    def _no_such_degree(self, sentence: str) -> Iterator[Found]:
        """Any fact can show it: you have it or not, wherever you write it."""
        for degree in claimed_degrees(sentence):
            # What you have typed yourself counts as you say it, also "gerade".
            if not any(
                shows_degree(fact.text, degree)
                or (fact.kind == "typed" and degree in claimed_degrees(fact.text))
                for fact in self._facts.values()
            ):
                yield Found(degree, f"{degree} is in none of your facts", "degree")

    def _job_has_ended(self, sentence: str) -> Iterator[Found]:
        """A writer likes "Zurzeit arbeite ich bei ...", also after your last job."""
        works_now = _WORKS_NOW.search(sentence)
        if works_now is None or self._is_typed(works_now.group()):
            return
        named = self._employers_in(sentence)
        jobs = [
            self._facts[fact_id]
            for fact_id in self.jobs()
            if not named or self._facts[fact_id].place in named
        ]
        if jobs and all(has_end(fact.text, self._today) for fact in jobs):
            words = works_now.group()
            ids = ", ".join(fact.fact_id for fact in jobs)
            yield Found(words, f'"{words}", but this job has an end ({ids})')

    def says(self, text: str) -> set[object]:
        """The names, numbers and degrees of a text, however they are written."""
        rest = without_names(text, {*self._employers, self._company})
        technologies, rest = self._technologies.take_out(rest)
        return {
            *(technology.casefold() for technology in technologies),
            *numbers(rest).values(),
            *lengths(text).values(),
            *self._employers_in(text),
            *claimed_degrees(text),
        }

    def _is_typed(self, words: str) -> bool:
        return any(
            fact.kind == "typed" and words.casefold() in fact.text.casefold()
            for fact in self._facts.values()
        )

    def at_companies(self, text: str) -> Iterator[tuple[str, str, str]]:
        """Sentence, company and technology, where a sentence names the last two."""
        for sentence in claims_in(text, self._company):
            rest = without_names(sentence, {*self._employers, self._company})
            technologies, _ = self._technologies.take_out(rest)
            for company in sorted(self._employers_in(sentence)):
                for technology in technologies:
                    yield sentence, company, technology

    def jobs(self) -> list[str]:
        """The facts that say from when to when you worked somewhere."""
        return [
            fact_id
            for fact_id, fact in self._facts.items()
            if fact.kind == "work" and has_period(fact.text, self._today)
        ]

    def _wrong_employer(self, text: str, facts: Sequence[Fact]) -> Iterator[Found]:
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
                reason = f"it names {name}, but no fact from there"
                yield Found(name, reason, "company")
        elif named:
            for fact in jobs:
                if fact.place not in named:
                    yield Found(
                        "",
                        f"it uses {fact.fact_id} from {fact.place}, but names only "
                        f"{' and '.join(sorted(named))}",
                        "one_company",
                    )

    def _more_than_a_part(
        self, sentence: str, facts: Sequence[Fact]
    ) -> Iterator[Found]:
        """You developed it with others, but it sounds as if you did it alone."""
        if _OWN_PROJECT.search(sentence):
            facts = [f for f in facts if f.kind in ("own_project", "typed")]
        elif employers := self._employers_in(sentence):
            facts = [f for f in facts if f.place in employers or f.kind == "typed"]
        together = [f.fact_id for f in facts if "mitentwickelt" in f.text.casefold()]
        alone = any(_ALONE.search(fact.text) for fact in facts)
        developed = _DEVELOPED.search(sentence)
        if together and not alone and developed and not _TOGETHER.search(sentence):
            yield Found(
                developed.group(),
                'it says "entwickelt", but the fact says "mitentwickelt" '
                f"({', '.join(together)})",
                "part",
            )

    def _sources(
        self, sentence: str, facts: Sequence[Fact], *, is_first: bool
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
            # A typed fact of this paragraph counts for any company.
            typed = [fact for fact in facts if fact.kind == "typed"]
            this_job = _Source(this_job.name, [*this_job.facts, *typed])
            return this_job, this_job
        return _Source(", ".join(fact.fact_id for fact in facts), facts), same_places

    def _not_shown(
        self, sentence: str, facts: Sequence[Fact], *, is_first: bool
    ) -> Iterator[Found]:
        for_technologies, for_numbers = self._sources(
            sentence, facts, is_first=is_first
        )
        text = without_names(sentence, {*self._employers, self._company})
        technologies, rest = self._technologies.take_out(text)
        for technology in technologies:
            if not any(shows(fact.text, technology) for fact in for_technologies.facts):
                reason = f"{technology} is not in {for_technologies.name}"
                yield Found(technology, reason, "technology")

        # Each number of "Juni 2021" can be right and the date still wrong: your job
        # began in March 2021 and ended in June 2026.
        shown_dates = {d for f in for_numbers.facts for d in month_dates(f.text)}
        shown_years = {n for f in for_numbers.facts for n in numbers(f.text).values()}
        for words in dates_with_month(rest):
            # Without the year, the numbers below report it.
            if words[-4:] in shown_years and not month_dates(words) <= shown_dates:
                yield Found(words, f"{words} is not in {for_numbers.name}", "date")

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
                    yield Found(words, reason, "time")

        for words, number in numbers(without_months(rest)).items():
            if not _has_number(for_numbers, number):
                reason = f"the number {number} is not in {for_numbers.name}"
                yield Found(words, reason, "number")
            elif _YEAR.fullmatch(number):
                for about, source in for_times.items():
                    if not _has_number(source, number):
                        reason = f"the number {number}{about} is not in {source.name}"
                        yield Found(words, reason, "number")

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
        self, technology: str, sentence: str, facts: Sequence[Fact]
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


def _to_fact(fact_id: str, text: str, place: Place | None) -> Fact:
    if place is None:
        # The second case is a run from before facts had a place.
        name = "languages" if fact_id == LANGUAGES_ID else "an unknown place"
        return Fact(fact_id, text, kind=name, place=name)
    if place.kind == "work":
        name = short_name(place.employer)
    else:
        name = "own projects" if place.kind == "own_project" else place.kind
    return Fact(fact_id, text, place.kind, name)


def _has_number(source: _Source, number: str) -> bool:
    return any(number in numbers(fact.text).values() for fact in source.facts)


def _starts_elsewhere(sentence: str, employer: str) -> bool:
    """Because "Dort war ich bis 2023, danach bei A" is about two employers."""
    before_the_name = normalize(sentence).split(normalize(employer))[0]
    return re.search(r"\bdort\b", before_the_name) is not None


def _hidden_own_project(text: str, facts: Sequence[Fact]) -> Iterator[Found]:
    projects = [fact.fact_id for fact in facts if fact.kind == "own_project"]
    if projects and not _OWN_PROJECT.search(text):
        reason = f"it uses an own project ({', '.join(projects)}), but doesn't say so"
        yield Found("", reason, "place")
