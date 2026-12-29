"""What the model reads: the rules in ``prompt.md``, the job ad and the facts."""

from collections.abc import Sequence
from pathlib import Path

from job_match_agent.language import Level, level_from_text, profile_levels
from job_match_agent.profile import Language

from cover_letter_agent.inputs.me import Place
from cover_letter_agent.writer.types import LetterRequest, Paragraph

_RULES = Path(__file__).parent / "prompt.md"
LANGUAGES_ID = "L1"

# Words, because a model copies a level like "B2" into the letter.
_IN_WORDS: dict[Level | None, str] = {
    None: "",  # the profile names no level
    "A1": "Grundkenntnisse",
    "A2": "Grundkenntnisse",
    "B1": "mittlere Kenntnisse",
    "B2": "gut",
    "C1": "sehr gut",
    "C2": "fließend",
}


def system_prompt(languages: Sequence[Language]) -> str:
    """The rules. The letter must not sound better than your German."""
    # Not format(): it would fail on any other brace in the rules.
    rules = _RULES.read_text(encoding="utf-8")
    return rules.replace("{level}", german_level(languages))


def german_level(languages: Sequence[Language]) -> Level:
    return profile_levels(languages).get("German") or "B2"


def user_prompt(request: LetterRequest) -> str:
    """The job ad and the facts. For a new try also the last letter."""
    job = request.job
    parts = [
        f"Job: {job.title}\nCompany: {job.employer}",
        f"<ad>\n{job.text}\n</ad>",
        f"<facts>\n{_by_place(request)}\n</facts>",
    ]
    if request.problems:
        problems = "\n".join(f"- {problem}" for problem in request.problems)
        parts += [
            f"<letter>\n{request.previous}\n</letter>",
            "This letter goes back to you. A program checked it and found these "
            f"problems:\n{problems}\n"
            "Correct only these problems. Keep every other sentence word for word, and "
            "add nothing new. If another fact shows what a paragraph says, add the ID "
            "of that fact to the paragraph. If no fact shows it, write only what the "
            "facts say, or leave it out. Answer with all paragraphs, also with those "
            "that have no problem.",
        ]
    elif request.comment:
        parts += [
            f"<letter>\n{request.previous}\n</letter>",
            "This letter goes back to you:\n"
            f"The applicant's comment: {request.comment}\n"
            "Write it again and do what is asked. Keep what is fine. If the "
            "applicant's comment and a rule about length, content or sound disagree, "
            "the comment wins. Everything must still be true. The letter has "
            f"{len(request.previous.split())} words now.",
        ]
    return "\n\n".join(parts)


def with_facts(paragraphs: Sequence[Paragraph]) -> str:
    """The last letter for a correction: a problem names a paragraph by its number.

    With the facts of each one. Otherwise the model has to guess them again, also for
    the paragraphs that it should keep.
    """
    return "\n".join(
        f'<paragraph number="{number}" facts="{", ".join(paragraph.facts)}">\n'
        f"{paragraph.text}\n</paragraph>"
        for number, paragraph in enumerate(paragraphs, start=1)
    )


def all_facts(facts: dict[str, str], languages: Sequence[Language]) -> dict[str, str]:
    """By ID. The languages are a fact too, so that a paragraph can name them."""
    if not languages:
        return facts
    spoken = ", ".join(_language(language) for language in languages)
    return facts | {LANGUAGES_ID: f"Sprachen: {spoken}"}


def _language(language: Language) -> str:
    level = level_from_text(language.level) if language.level else None
    return f"{language.language} {_IN_WORDS[level]}".strip()


def _by_place(request: LetterRequest) -> str:
    """The facts of one place stand together, or the model mixes up the employers."""
    groups: dict[str, list[str]] = {}
    for fact_id, fact in all_facts(request.facts, request.languages).items():
        if fact_id == LANGUAGES_ID:
            heading = "Languages"
        else:
            heading = place_heading(request.places.get(fact_id))
        groups.setdefault(heading, []).append(f"{fact_id}: {fact}")
    for fact_id, sentence in request.typed.items():
        # prompt.md names this heading
        groups.setdefault("Written by the applicant", []).append(
            f"{fact_id}: {sentence}"
        )
    return "\n\n".join(
        "\n".join([f"{heading}:", *facts]) for heading, facts in groups.items()
    )


def place_heading(place: Place | None) -> str:
    if place is None:
        return "Place not known"
    if place.kind == "work":
        return f"{place.employer} (employer)"
    if place.kind == "own_project":
        return "Own projects (no employer)"
    if place.kind == "about_me":
        return "About the applicant"  # prompt.md names this heading
    return "Education"
