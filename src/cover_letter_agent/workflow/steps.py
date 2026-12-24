"""The four steps of a run. ``graph.py`` puts them in order."""

from pathlib import Path

from langgraph.types import interrupt

from cover_letter_agent.export import ExportError, with_contact
from cover_letter_agent.inputs.load import Inputs
from cover_letter_agent.workflow.checks import find_problems
from cover_letter_agent.workflow.state import Decision, LetterState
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
            comment=state["comment"],
        )
        text = await self._writer.write(request)
        return {"text": text, "version": state["version"] + 1}

    async def check(self, state: LetterState) -> LetterState:
        return {"problems": find_problems(state["text"])}

    async def review(self, state: LetterState) -> LetterState:
        """Pauses the run until there is a decision.

        When the run resumes, this step runs again from its top. So nothing
        with a side effect may stand above ``interrupt()``.
        """
        decision: Decision = interrupt(state["text"], response_schema=Decision)
        if decision.action == "approve":
            return {"action": "approve"}
        if decision.action == "edit":
            version = state["version"] + 1
            return {"action": "edit", "text": decision.text, "version": version}
        return {"action": "send_back", "comment": decision.text}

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


def after_review(state: LetterState) -> str:
    """The decision. ``graph.py`` says which step follows it."""
    return state["action"]
