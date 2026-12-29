"""The steps of a run. ``graph.py`` puts them in order."""

from collections.abc import Iterable, Sequence
from datetime import date
from pathlib import Path

from langgraph.types import interrupt

from cover_letter_agent.claims.check import Claim, check_paragraphs, real_gaps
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
from cover_letter_agent.letter import (
    as_in_letter,
    letter_text,
    only_paragraphs,
    split_letter,
    split_parts,
)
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
        asked = _typed_in_the_letter(state)
        written = await self._write(
            state,
            previous=only_paragraphs(state["text"]),
            comment=state["comment"],
            asked=asked,
        )
        # An edit can bring back a paragraph of this letter. Its facts come back then.
        # Not after a correction: what it has taken out is no old mistake of the writer.
        known = [*state.get("known", []), *_dumped(_written(state))]
        return written | {"fixes": 0, "known": known, "asked": asked}

    async def check(self, state: LetterState) -> LetterState:
        """The same for the text of the writer and for yours."""
        return check_letter(state)

    async def fix(self, state: LetterState) -> LetterState:
        """Lets the writer correct what the check found.

        If it can't, the letter stays, and you review it with its problems. A failed
        run would be worse, because there is a letter to decide on.
        """
        version = state["version"]
        problems = _for_the_writer(state)
        self._report(Corrects(version, tuple(problems)))
        written: LetterState = {}
        try:
            written = await self._write(
                state,
                previous=with_facts(_written(state)),
                problems=problems,
                asked=state.get("asked", []),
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
        old_inputs = Inputs.model_validate(state["inputs"])
        update: LetterState = {
            "action": answer.action,
            "decided": state["version"],
            "inputs": answer.inputs.model_dump(mode="json"),
            "changed": changed_files(old_inputs, answer.inputs),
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
                update["text"] = answer.text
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
        asked: Sequence[str],
    ) -> LetterState:
        """Picks the writer and what it gets. The contact details stay here.

        ``asked`` are the typed facts that the new letter has to keep.
        """
        inputs = Inputs.model_validate(state["inputs"])
        typed = state.get("typed", {})
        around = split_parts(state["text"])
        request = LetterRequest(
            job=inputs.job,
            languages=inputs.profile.languages,
            facts=inputs.me.facts,
            places=inputs.me.places,
            previous=previous,
            comment=comment,
            problems=tuple(problems),
            typed={fact_id: typed[fact_id] for fact_id in asked},
        )
        draft = await self._pick_writer(inputs.job).write(request)
        texts = [paragraph.text for paragraph in draft.paragraphs]
        written = [
            Paragraph(facts=paragraph.facts, text=text)
            for paragraph, text in zip(
                draft.paragraphs, as_in_letter(texts, around.salutation), strict=True
            )
        ]
        text = letter_text(texts, around)
        after = split_parts(text)
        closing = [
            Paragraph(facts=(), text=line)
            for line in (after.invitation, after.greeting)
            if line
        ]
        return {
            "text": text,
            "written": _dumped(written),
            "paragraphs": _dumped([*written, *closing]),
            # Those of the last letter. The check writes them for this one.
            "problems": [],
            "claims": [],
            "gaps": list(draft.gaps),
            "version": state["version"] + 1,
        }


def check_letter(state: LetterState) -> LetterState:
    """Changes and saves nothing. So an approval can ask what the check would find.

    A run saved by older code has no heading, and gets it here: the check runs before
    each review, so a run without a heading has never shown it to you.

    Counting the pages needs your contact details. The writer never gets them, only the
    number of pages.
    """
    inputs = Inputs.model_validate(state["inputs"])
    heading: LetterState = {} if "subject" in state else new_heading(inputs.job)
    letter = _whole_letter(state | heading, inputs.me.contact)
    written = _written(state)
    known = [Paragraph.model_validate(part) for part in state.get("known", [])]
    _, texts = split_letter(state["text"])
    paragraphs, claims, typed = check_paragraphs(
        texts, [*written, *known], inputs, date.today(), state.get("typed")
    )
    # Two claims can have the same sentence, for "1.000" and for "1000".
    sentences = dict.fromkeys(map(str, claims))
    return heading | {
        # Saved here for a run of older code, before "paragraphs" changes.
        "written": _dumped(written),
        "typed": typed,
        "left_out": _left_out(state, paragraphs),
        "paragraphs": _dumped(paragraphs),
        "problems": [*find_problems(letter), *sentences],
        "claims": [claim.model_dump(mode="json") for claim in claims],
        "gaps": real_gaps(state.get("gaps", []), inputs, date.today()),
    }


def changed_files(old: Inputs, new: Inputs) -> list[str]:
    """Compares the values, so a new comment in ``me.toml`` is no change."""
    changed = []
    if new.profile != old.profile:
        changed.append("profile")
    if new.me != old.me:
        changed.append("me")
    return changed


def _typed_in_the_letter(state: LetterState) -> list[str]:
    """The typed facts that stand in the paragraphs that a writer writes again.

    Not those that you have deleted, or they would come back. And not those in your
    invitation or greeting, because these stay as they are.
    """
    typed = state.get("typed", {})
    body = split_parts(state["text"]).body
    paragraphs = map(Paragraph.model_validate, state.get("paragraphs", []))
    return list(
        dict.fromkeys(
            fact_id
            for paragraph in paragraphs
            if paragraph.text in body
            for fact_id in paragraph.facts
            if fact_id in typed
        )
    )


def _left_out(state: LetterState, paragraphs: Sequence[Paragraph]) -> list[str]:
    """The typed facts that the writer got and no paragraph of its letter names.

    That is no problem for the writer, because your comment can be "ohne Gehalt". After
    your own edit, what you have typed again is not missing any more, and what you
    delete now is not left out by the writer.
    """
    named = {fact_id for paragraph in paragraphs for fact_id in paragraph.facts}
    is_writers = state.get("decided", 0) < state["version"]
    before = state.get("asked", []) if is_writers else state.get("left_out", [])
    return [fact_id for fact_id in before if fact_id not in named]


def _for_the_writer(state: LetterState) -> list[str]:
    """The problems without those about your own words. No writer may correct these."""
    claims = map(Claim.model_validate, state.get("claims", []))
    yours = {str(claim) for claim in claims if claim.typed}
    return [problem for problem in state["problems"] if problem not in yours]


def _written(state: LetterState) -> list[Paragraph]:
    """What the writer wrote last. Older code saved it only as ``paragraphs``."""
    # Not "or": an empty list means that the writer wrote nothing.
    saved = state["written"] if "written" in state else state.get("paragraphs", [])
    return [Paragraph.model_validate(paragraph) for paragraph in saved]


def _dumped(paragraphs: Iterable[Paragraph]) -> list[dict[str, object]]:
    """As plain values, the only ones that a run saves."""
    return [paragraph.model_dump(mode="json") for paragraph in paragraphs]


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
    """The next step. No writer changes what you have just edited, see ``review``."""
    may_fix = state.get("fixes", 0) < MAX_FIXES
    return "fix" if _for_the_writer(state) and may_fix else "review"


def after_review(state: LetterState) -> str:
    """The decision. ``graph.py`` says which step follows it."""
    return state["action"]
