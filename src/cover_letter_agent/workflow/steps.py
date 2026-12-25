"""The steps of a run. ``graph.py`` puts them in order."""

from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path

from langgraph.types import interrupt

from cover_letter_agent.claims.compare import false_claims
from cover_letter_agent.export import ExportError, with_contact
from cover_letter_agent.inputs.load import Inputs
from cover_letter_agent.letter import letter_text, only_paragraphs
from cover_letter_agent.workflow.checks import find_problems
from cover_letter_agent.workflow.state import Answer, LetterState
from cover_letter_agent.writer.prompt import with_facts
from cover_letter_agent.writer.types import (
    LetterRequest,
    Paragraph,
    PickWriter,
    WriterError,
)

MAX_FIXES = 1  # more would cost more requests, and you review the letter anyway

# Gets a line for you while a step runs.
type Report = Callable[[str], None]


class LetterSteps:
    """Each step returns only the fields it changes."""

    def __init__(self, pick_writer: PickWriter, letters: Path, report: Report) -> None:
        self._pick_writer = pick_writer
        self._letters = letters
        self._report = report

    async def draft(self, state: LetterState) -> LetterState:
        """A new letter. After a send back the writer also gets the last one."""
        written = await self._write(
            state,
            previous=only_paragraphs(state["text"]),
            comment=state["comment"],
        )
        return written | {"fixes": 0}

    async def check(self, state: LetterState) -> LetterState:
        """After an edit there are no paragraphs, so only the length counts."""
        inputs = Inputs.model_validate(state["inputs"])
        return {
            "problems": [
                *find_problems(state["text"]),
                *false_claims(_paragraphs(state), inputs, date.today()),
            ]
        }

    async def fix(self, state: LetterState) -> LetterState:
        """Lets the writer correct what the check found.

        If it can't, the letter stays, and you review it with its problems. A failed
        run would be worse, because there is a letter to decide on.
        """
        version = f"version {state['version']}"
        self._report(f"the check found problems in {version}, now correcting them:")
        for problem in state["problems"]:
            self._report(f"  {problem}")
        written: LetterState = {}
        try:
            written = await self._write(
                state,
                previous=with_facts(_paragraphs(state)),
                problems=state["problems"],
            )
        except WriterError as exc:
            self._report(f"{version} stays as it is: {exc}")
        return written | {"fixes": state.get("fixes", 0) + 1}

    async def review(self, state: LetterState) -> LetterState:
        """Pauses the run until there is a decision, and saves its new inputs.

        When the run resumes, this step runs again from its top. So nothing
        with a side effect may stand above ``interrupt()``.
        """
        answer: Answer = interrupt(state["text"], response_schema=Answer)
        update: LetterState = {
            "action": answer.action,
            "decided": state["version"],
            "inputs": answer.inputs.model_dump(mode="json"),
            "changed": _changed(Inputs.model_validate(state["inputs"]), answer.inputs),
        }
        if answer.action == "edit":
            update["text"] = answer.text
            update["paragraphs"] = []
            update["gaps"] = []
            # You wrote this version yourself, so you know it.
            update["version"] = update["decided"] = state["version"] + 1
        elif answer.action == "send_back":
            update["comment"] = answer.text
        return update

    async def export(self, state: LetterState) -> LetterState:
        """Raises ``ExportError``."""
        contact = Inputs.model_validate(state["inputs"]).me.contact
        path = self._letters / f"{state['run_id']}.txt"
        try:
            self._letters.mkdir(parents=True, exist_ok=True)
            path.write_text(with_contact(contact, state["text"]), encoding="utf-8")
        except OSError as exc:
            raise ExportError(str(exc)) from exc
        return {"path": str(path)}

    async def _write(
        self,
        state: LetterState,
        *,
        previous: str,
        comment: str = "",
        problems: Sequence[str] = (),
    ) -> LetterState:
        """Picks the writer and what it gets. The contact details stay here."""
        inputs = Inputs.model_validate(state["inputs"])
        request = LetterRequest(
            job=inputs.job,
            languages=inputs.profile.languages,
            facts=inputs.me.facts,
            places=inputs.me.places,
            previous=previous,
            comment=comment,
            problems=tuple(problems),
        )
        draft = await self._pick_writer(inputs.job).write(request)
        saved = draft.model_dump(mode="json")
        return {
            "text": letter_text([paragraph.text for paragraph in draft.paragraphs]),
            "paragraphs": saved["paragraphs"],
            "gaps": saved["gaps"],
            "version": state["version"] + 1,
        }


def _changed(old: Inputs, new: Inputs) -> list[str]:
    """Compares the values, so a new comment in ``me.toml`` is no change."""
    changed = []
    if new.profile != old.profile:
        changed.append("profile")
    if new.me != old.me:
        changed.append("me")
    return changed


def _paragraphs(state: LetterState) -> list[Paragraph]:
    return [Paragraph.model_validate(saved) for saved in state.get("paragraphs", [])]


def after_check(state: LetterState) -> str:
    """The next step. Your own text has no paragraphs, so no writer changes it."""
    may_fix = state.get("paragraphs") and state.get("fixes", 0) < MAX_FIXES
    return "fix" if state["problems"] and may_fix else "review"


def after_review(state: LetterState) -> str:
    """The decision. ``graph.py`` says which step follows it."""
    return state["action"]
