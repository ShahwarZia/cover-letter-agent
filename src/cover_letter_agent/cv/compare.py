"""Compares the profile and the career from a new CV with your saved ones.

So you choose only what has changed, and what you have written yourself stays.
"""

from collections.abc import Callable, Hashable, Sequence

from job_match_agent.language import LANGUAGES
from job_match_agent.profile import CvText, Language, Profile, Role
from job_match_agent.text import normalize
from pydantic import BaseModel

from cover_letter_agent.cv.career import shows
from cover_letter_agent.interview.career import Career, Station, same_station
from cover_letter_agent.interview.lines import lines_key

# By each name of a language: all of its names. language_from_name() only looks for a
# part of the name: "Deutsche Gebärdensprache" would be German too, and get lost.
_LANGUAGE_NAMES = {
    name: names
    for forms in LANGUAGES
    for names in [tuple(map(normalize, (*forms.german, *forms.english)))]
    for name in names
}


class Entries(BaseModel):
    """Some entries of a profile."""

    search_terms: tuple[str, ...] = ()
    skills: tuple[str, ...] = ()
    roles: tuple[Role, ...] = ()
    education: tuple[str, ...] = ()
    languages: tuple[Language, ...] = ()


def with_my_names(saved: Profile, new: Profile) -> Profile:
    """The new profile, but each language has the name that you use already.

    A German CV says "Deutsch", and your profile can say "German".
    """

    def my_name(name: str) -> str:
        same = [
            entry.language
            for entry in saved.languages
            if _names(entry.language) == _names(name)
        ]
        # Your profile can have both names, from the time before this function.
        return name if name in same or not same else same[0]

    languages = tuple(
        entry.model_copy(update={"language": my_name(entry.language)})
        for entry in new.languages
    )
    return new.model_copy(update={"languages": languages})


def new_entries(saved: Profile, new: Profile) -> Entries:
    """What only the new profile has."""
    return Entries(
        search_terms=_missing(new.search_terms, saved.search_terms, normalize),
        skills=_missing(new.skills, saved.skills, normalize),
        roles=_missing(new.roles, saved.roles, _role),
        education=_missing(new.education, saved.education, normalize),
        languages=_missing(new.languages, saved.languages, _language),
    )


def gone_entries(saved: Profile, new: Profile, cv_text: str) -> Entries:
    """What only the saved profile has, and the CV doesn't show either.

    The model sometimes forgets an entry, so its profile alone proves nothing. But if
    the new profile has the same job with another end, or the same language with another
    level, the old form is gone, also if the CV still has all of its words.

    Never a search term: the model invents these, and other ones each time.
    """
    cv = CvText(cv_text)
    changed_jobs = {_job(role) for role in new.roles}
    # Without a level, the model has most likely only forgotten it.
    changed_languages = {
        normalize(entry.language) for entry in new.languages if entry.level is not None
    }

    def shows_role(role: Role) -> bool:
        years = {role.start_year, role.end_year} - {None}
        return cv.contains(role.title) and years <= cv.years

    def shows_language(entry: Language) -> bool:
        return any(map(cv.contains, _names(entry.language))) and (
            entry.level is None or cv.contains(entry.level)
        )

    return Entries(
        skills=tuple(
            skill
            for skill in _missing(saved.skills, new.skills, normalize)
            if not cv.contains(skill)
        ),
        roles=tuple(
            role
            for role in _missing(saved.roles, new.roles, _role)
            if _job(role) in changed_jobs or not shows_role(role)
        ),
        education=tuple(
            degree
            for degree in _missing(saved.education, new.education, normalize)
            if not cv.contains(degree)
        ),
        languages=tuple(
            entry
            for entry in _missing(saved.languages, new.languages, _language)
            if normalize(entry.language) in changed_languages
            or not shows_language(entry)
        ),
    )


def new_stations(saved: Career, new: Career) -> tuple[Station, ...]:
    """What only the new career has. A job with another end or other lines is new."""
    return _missing(new.stations, saved.stations, _station)


def gone_stations(saved: Career, new: Career, cv_text: str) -> tuple[Station, ...]:
    """What only the saved career has, by the same rules as for the profile.

    If the same job is there in a new form, its old form is gone. Any other station is
    only gone if the CV doesn't show it either.
    """
    changed = {same_station(station) for station in new_stations(saved, new)}
    return tuple(
        station
        for station in _missing(saved.stations, new.stations, _station)
        if same_station(station) in changed or not shows(cv_text, station)
    )


def _missing[T](
    entries: Sequence[T], others: Sequence[T], key: Callable[[T], Hashable]
) -> tuple[T, ...]:
    """The entries that ``others`` doesn't have. ``key`` says which ones are equal."""
    known = {key(entry) for entry in others}
    return tuple(entry for entry in entries if key(entry) not in known)


def _role(role: Role) -> Hashable:
    return _job(role), role.end_year


def _job(role: Role) -> Hashable:
    """The same job, also if it has ended by now."""
    return normalize(role.title), role.start_year


def _station(station: Station) -> Hashable:
    values = (station.title, station.place, station.time)
    return station.kind, *map(normalize, values), lines_key(station.lines)


def _language(entry: Language) -> Hashable:
    return normalize(entry.language), normalize(entry.level or "")


def _names(language: str) -> tuple[str, ...]:
    """All names of this language that the app knows, the same ones for "Deutsch" and
    "German"."""
    name = normalize(language)
    return _LANGUAGE_NAMES.get(name, (name,))
