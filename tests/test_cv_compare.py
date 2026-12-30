"""What is new in a CV and what is gone. ``test_compare.py`` is about the letters."""

import pytest
from job_match_agent.profile import Language, Profile, Role

from cover_letter_agent.cv.compare import (
    Entries,
    gone_entries,
    new_entries,
    with_my_names,
)
from cover_letter_agent.inputs.load import load_sample

SAVED = load_sample().profile
ENGLISH = Language(language="Englisch", level="B2")
JOB = Role(title="Softwareentwicklerin", start_year=2021, end_year=None)


def _with(**fields: object) -> Profile:
    return SAVED.model_copy(update=fields)


def test_the_same_profile_has_nothing_new() -> None:
    # Capital letters and spaces make no difference.
    same = _with(skills=("vue  3", *SAVED.skills[1:]))
    assert new_entries(SAVED, same) == Entries()
    assert gone_entries(SAVED, same, "") == Entries()


def test_each_kind_of_entry_can_be_new_or_gone() -> None:
    entries = Entries(
        skills=("Rust",),
        roles=(JOB,),
        education=("M.Sc. Informatik",),
        languages=(Language(language="Dänisch", level=None),),
    )
    more = _with(
        skills=(*SAVED.skills, *entries.skills),
        roles=(*SAVED.roles, *entries.roles),
        education=(*SAVED.education, *entries.education),
        languages=(*SAVED.languages, *entries.languages),
    )
    assert new_entries(SAVED, more) == entries
    assert gone_entries(more, SAVED, "Vue 3") == entries


def test_what_the_model_has_only_forgotten_is_not_gone() -> None:
    saved = _with(
        skills=("Rust",),
        roles=(JOB,),
        education=("M.Sc. Informatik",),
        languages=(ENGLISH, Language(language="Dänisch", level=None)),
    )
    new = _with(skills=(), roles=(), education=(), languages=())
    cv = """2021 – heute Softwareentwicklerin, Rust
        M.Sc. Informatik
        Dänisch, Englisch: B2"""
    assert gone_entries(saved, new, cv) == Entries()


def test_a_search_term_can_be_new_but_never_gone() -> None:
    """The model invents them, and other ones each time."""
    new = _with(search_terms=("Webentwickler",))
    assert new_entries(SAVED, new) == Entries(search_terms=("Webentwickler",))
    assert gone_entries(SAVED, new, "") == Entries()


@pytest.mark.parametrize(
    ("old", "new", "cv"),
    [
        (None, 2026, "2021 – 2026 Softwareentwicklerin"),  # it has ended
        # The old end is still in the CV, because the studies ended in that year.
        (2024, 2026, "2021 – 2026 Softwareentwicklerin\n2024 M.Sc. Informatik"),
        (2024, None, "2021 – heute Softwareentwicklerin\n2024 M.Sc. Informatik"),
    ],
)
def test_a_job_with_another_end_replaces_the_old_one(
    old: int | None, new: int | None, cv: str
) -> None:
    """Otherwise you would have the same job twice."""
    before = JOB.model_copy(update={"end_year": old})
    after = JOB.model_copy(update={"end_year": new})
    saved, found = _with(roles=(before,)), _with(roles=(after,))
    assert new_entries(saved, found) == Entries(roles=(after,))
    assert gone_entries(saved, found, cv) == Entries(roles=(before,))


def test_another_job_with_the_same_title_replaces_nothing() -> None:
    later = Role(title=JOB.title, start_year=2024, end_year=None)
    saved, found = _with(roles=(JOB,)), _with(roles=(later,))
    cv = "2024 – heute Softwareentwicklerin\n2021 – 2024 Softwareentwicklerin"
    assert new_entries(saved, found) == Entries(roles=(later,))
    assert gone_entries(saved, found, cv) == Entries()


def test_a_language_with_another_level_replaces_the_old_one() -> None:
    """Although "Englisch" and "B2" are both still in the CV."""
    better = Language(language="Englisch", level="C1")
    german = Language(language="Deutsch", level="B2")
    saved, found = _with(languages=(ENGLISH,)), _with(languages=(german, better))
    assert new_entries(saved, found) == Entries(languages=(german, better))
    cv = "Deutsch: B2, Englisch: C1"
    assert gone_entries(saved, found, cv) == Entries(languages=(ENGLISH,))


def test_a_level_that_the_model_has_forgotten_replaces_nothing() -> None:
    without = Language(language="Englisch", level=None)
    saved, found = _with(languages=(ENGLISH,)), _with(languages=(without,))
    assert gone_entries(saved, found, "Englisch: B2") == Entries()


type _Languages = list[tuple[str, str | None]]


def _speaks(*languages: tuple[str, str | None]) -> Profile:
    return _with(
        languages=tuple(
            Language(language=name, level=level) for name, level in languages
        )
    )


def _pairs(entries: Entries) -> _Languages:
    return [(entry.language, entry.level) for entry in entries.languages]


@pytest.mark.parametrize(
    ("found", "cv", "new", "gone"),
    [
        ([("Deutsch", "B2")], "Deutsch: B2", [], []),
        # Another level, with the name that I use.
        ([("Deutsch", "C1")], "Deutsch: C1", [("German", "C1")], [("German", "B2")]),
        # The model has forgotten the level, or all of it.
        ([("Deutsch", None)], "Deutsch: B2", [("German", None)], []),
        ([], "Deutsch: B2", [], []),
        ([], "Englisch: B2", [], [("German", "B2")]),
        # A language of its own, although "Deutsch" is in its name.
        (
            [("Deutsche Gebärdensprache", "B2")],
            "Deutsche Gebärdensprache: B2",
            [("Deutsche Gebärdensprache", "B2")],
            [("German", "B2")],
        ),
        # The app doesn't know this one.
        ([("Urdu", None)], "Urdu, German B2", [("Urdu", None)], []),
    ],
)
def test_german_and_deutsch_are_the_same_language(
    found: _Languages, cv: str, new: _Languages, gone: _Languages
) -> None:
    saved = _speaks(("German", "B2"))
    profile = with_my_names(saved, _speaks(*found))
    assert _pairs(new_entries(saved, profile)) == new
    assert _pairs(gone_entries(saved, profile, cv)) == gone


def test_a_profile_with_both_names_keeps_them() -> None:
    """I have taken over "Deutsch" when the app still took it for another language."""
    saved = _speaks(("German", "B2"), ("Deutsch", "B2"))
    profile = with_my_names(saved, _speaks(("Deutsch", "B2")))
    assert _pairs(new_entries(saved, profile)) == []
    assert _pairs(gone_entries(saved, profile, "Deutsch: B2")) == []
