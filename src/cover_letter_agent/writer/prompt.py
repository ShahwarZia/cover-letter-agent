"""What the model reads: the rules in ``prompt.md``, the job ad and the facts."""

from collections.abc import Sequence
from pathlib import Path

from job_match_agent.language import Level, level_from_text, profile_levels
from job_match_agent.profile import Language

from cover_letter_agent.inputs.me import Place
from cover_letter_agent.writer.types import LetterRequest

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
    level = profile_levels(languages).get("German") or "B2"
    # Not format(): it would fail on any other brace in the rules.
    return _RULES.read_text(encoding="utf-8").replace("{level}", level)


def user_prompt(request: LetterRequest) -> str:
    """The job ad and the facts. For a send back also the last letter."""
    job = request.job
    parts = [
        f"Job: {job.title}\nCompany: {job.employer}",
        f"<ad>\n{job.text}\n</ad>",
        f"<facts>\n{_by_place(request)}\n</facts>",
    ]
    if request.comment:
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
            heading = _heading(request.places.get(fact_id))
        groups.setdefault(heading, []).append(f"{fact_id}: {fact}")
    return "\n\n".join(
        "\n".join([f"{heading}:", *facts]) for heading, facts in groups.items()
    )


def _heading(place: Place | None) -> str:
    if place is None:
        return "Place not known"
    if place.kind == "work":
        return f"{place.employer} (employer)"
    if place.kind == "own_project":
        return "Own projects (no employer)"
    if place.kind == "about_me":
        return "About the applicant"  # prompt.md names this heading
    return "Education"
