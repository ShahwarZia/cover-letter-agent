"""The four steps of a run. ``graph.py`` puts them in order."""

from pathlib import Path

from langgraph.types import interrupt

from cover_letter_agent.export import ExportError, with_contact
from cover_letter_agent.inputs.load import Inputs
from cover_letter_agent.workflow.checks import find_problems
from cover_letter_agent.workflow.state import Answer, LetterState
from cover_letter_agent.writer import LetterRequest, Writer


class LetterSteps:
    """Each step returns only the fields it changes."""

    def __init__(self, writer: Writer, letters: Path) -> None:
        self._writer = writer
        self._letters = letters

    async def draft(self, state: LetterState) -> LetterState:
        """Picks what the writer gets. The contact details stay here."""
        inputs = Inputs.model_validate(state["inputs"])
        request = LetterRequest(
            job=inputs.job,
            skills=inputs.profile.skills,
            languages=inputs.profile.languages,
            facts=inputs.me.facts,
            places=inputs.me.places,
            comment=state["comment"],
        )
        text = await self._writer.write(request)
        return {"text": text, "version": state["version"] + 1}

    async def check(self, state: LetterState) -> LetterState:
        return {"problems": find_problems(state["text"])}

    async def review(self, state: LetterState) -> LetterState:
        """Pauses the run until there is a decision, and saves its new inputs.

        When the run resumes, this step runs again from its top. So nothing
        with a side effect may stand above ``interrupt()``.
        """
        answer: Answer = interrupt(state["text"], response_schema=Answer)
        update: LetterState = {
            "action": answer.action,
            "inputs": answer.inputs.model_dump(mode="json"),
            "changed": _changed(Inputs.model_validate(state["inputs"]), answer.inputs),
        }
        if answer.action == "edit":
            update["text"] = answer.text
            update["version"] = state["version"] + 1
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


def _changed(old: Inputs, new: Inputs) -> list[str]:
    """Compares the values, so a new comment in ``me.toml`` is no change."""
    changed = []
    if new.profile != old.profile:
        changed.append("profile")
    if new.me != old.me:
        changed.append("me")
    return changed


def after_review(state: LetterState) -> str:
    """The decision. ``graph.py`` says which step follows it."""
    return state["action"]
