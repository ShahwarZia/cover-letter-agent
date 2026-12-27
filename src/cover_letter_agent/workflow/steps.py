"""The steps of a run. ``graph.py`` puts them in order."""

from collections.abc import Sequence
from datetime import date
from pathlib import Path

from langgraph.types import interrupt

from cover_letter_agent.claims.compare import false_claims
from cover_letter_agent.events import Corrects, NotCorrected, Report
from cover_letter_agent.export.pdf import (
    ExportError,
    WholeLetter,
    letter_pdf,
    pdf_name,
)
from cover_letter_agent.export.signature import PickSignature
from cover_letter_agent.inputs.load import Inputs
from cover_letter_agent.inputs.me import Contact
from cover_letter_agent.letter import letter_text, only_paragraphs
from cover_letter_agent.workflow.checks import find_problems
from cover_letter_agent.workflow.state import Answer, LetterState, new_heading
from cover_letter_agent.writer.prompt import with_facts
from cover_letter_agent.writer.types import (
    LetterRequest,
    Paragraph,
    PickWriter,
    WriterError,
)

MAX_FIXES = 1  # more would cost more requests, and you review the letter anyway


class LetterSteps:
    """Each step returns only the fields it changes."""

    def __init__(
        self,
        pick_writer: PickWriter,
        pick_signature: PickSignature,
        letters: Path,
        report: Report,
    ) -> None:
        self._pick_writer = pick_writer
        self._pick_signature = pick_signature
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
        """Your own text has no paragraphs, so only its length counts.

        A run saved by older code has no heading, and gets it here: this step runs
        before each review, so a run without a heading has never shown it to you.

        Counting the pages needs your contact details. The writer never gets them, only
        the number of pages.
        """
        inputs = Inputs.model_validate(state["inputs"])
        heading: LetterState = {} if "subject" in state else new_heading(inputs.job)
        letter = _whole_letter(state | heading, inputs.me.contact)
        claims = false_claims(_paragraphs(state), inputs, date.today())
        # Two claims can have the same sentence, for "1.000" and for "1000".
        sentences = dict.fromkeys(map(str, claims))
        return heading | {
            "problems": [*find_problems(letter), *sentences],
            "claims": [claim.model_dump(mode="json") for claim in claims],
        }

    async def fix(self, state: LetterState) -> LetterState:
        """Lets the writer correct what the check found.

        If it can't, the letter stays, and you review it with its problems. A failed
        run would be worse, because there is a letter to decide on.
        """
        version = state["version"]
        self._report(Corrects(version, tuple(state["problems"])))
        written: LetterState = {}
        try:
            written = await self._write(
                state,
                previous=with_facts(_paragraphs(state)),
                problems=state["problems"],
            )
        except WriterError as exc:
            self._report(NotCorrected(version, str(exc)))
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
            update["version"] = state["version"] + 1
            # If only the heading changes, the paragraphs stay. With new facts the check
            # can find a problem in them, but no writer may change what you just edited.
            update["fixes"] = MAX_FIXES
            if answer.recipient is not None:
                update["recipient"] = list(answer.recipient)
            if answer.subject is not None:
                update["subject"] = list(answer.subject)
            if answer.text.strip():
                # The whole text is in your file, so you know this version.
                update["decided"] = update["version"]
                if answer.text != state["text"]:
                    update["text"] = answer.text
                    update["paragraphs"] = []
                    update["gaps"] = []
        elif answer.action == "send_back":
            update["comment"] = answer.text
        return update

    async def export(self, state: LetterState) -> LetterState:
        """Only adds your contact details, the date and your signature.

        Raises ``ExportError``.
        """
        inputs = Inputs.model_validate(state["inputs"])
        contact = inputs.me.contact
        # Not from the state: a run never saves the picture.
        signature = self._pick_signature(inputs.job)
        pdf = letter_pdf(_whole_letter(state, contact), signature)
        folder = self._letters / state["run_id"]
        path = folder / pdf_name(contact.name)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            path.write_bytes(pdf)
        except OSError as exc:
            # Not str(exc): it can hold the path of the PDF, and so your name.
            raise ExportError(f"{folder}: {exc.strerror}") from None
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


def _whole_letter(state: LetterState, contact: Contact) -> WholeLetter:
    """One function for the check and the export, so that both lay out the same."""
    return WholeLetter(
        contact=contact,
        recipient=state["recipient"],
        subject=state["subject"],
        text=state["text"],
        day=date.today(),
    )


def after_check(state: LetterState) -> str:
    """The next step. Your own text has no paragraphs, so no writer changes it."""
    may_fix = state.get("paragraphs") and state.get("fixes", 0) < MAX_FIXES
    return "fix" if state["problems"] and may_fix else "review"


def after_review(state: LetterState) -> str:
    """The decision. ``graph.py`` says which step follows it."""
    return state["action"]
