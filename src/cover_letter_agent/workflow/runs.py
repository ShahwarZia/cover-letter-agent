"""Saved runs: create, start, show, decide on, retry or discard one, and list them."""

import asyncio
import json
from collections.abc import AsyncGenerator, Callable, Iterable, Sequence
from contextlib import asynccontextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import START
from langgraph.types import Command, StateSnapshot
from langsmith import tracing_context

from cover_letter_agent.claims.check import Claim
from cover_letter_agent.events import Report
from cover_letter_agent.export.pdf import ExportError, WholeLetter, letter_pictures
from cover_letter_agent.export.signature import PickSignature
from cover_letter_agent.heading import new_recipient
from cover_letter_agent.inputs.job import Job
from cover_letter_agent.inputs.load import Inputs
from cover_letter_agent.inputs.me import Contact, Place
from cover_letter_agent.workflow.graph import LetterGraph, build_graph
from cover_letter_agent.workflow.state import (
    Answer,
    Decision,
    LetterState,
    new_heading,
    new_state,
)
from cover_letter_agent.workflow.steps import (
    MAX_FIXES,
    LetterSteps,
    changed_files,
    check_letter,
)
from cover_letter_agent.writer.prompt import all_facts
from cover_letter_agent.writer.types import Paragraph, PickWriter, WriterError

# failed: a step ended with an error.
# unfinished: no error, so it was stopped or killed, it is only saved and not written
# yet, or it still runs in another window.
type Status = Literal["waiting", "exported", "failed", "unfinished"]

# Takes the inputs of a run and returns them as they are now. A function, so that
# this file doesn't need to know where your files are.
type Refresh = Callable[[Inputs], Inputs]

# Marks one call of LetterRuns._run(). A task inherits it from the task that starts it.
_CALL: ContextVar[object] = ContextVar("call")


@dataclass(frozen=True)
class Letter:
    """A saved run: the current text and where it stands."""

    run_id: str
    job: Job | None  # None: older code was killed before the first step of the run
    status: Status
    version: int
    text: str
    problems: tuple[str, ...]
    path: str  # of the exported file, empty before
    recipient: tuple[str, ...] = ()  # the company and its address, line by line
    subject: tuple[str, ...] = ()
    # Both empty in a run from before a model wrote the letters:
    paragraphs: tuple[Paragraph, ...] = ()  # of the text, with the facts of each
    gaps: tuple[str, ...] = ()  # what the ad asks for and no fact shows
    changed: tuple[str, ...] = ()  # "profile", "me": changed at the last decision
    decided: int = 0  # the version of your last decision, 0 before the first one
    failed_step: str = ""  # "draft", "check", "fix" or "export", only if it failed
    claims: tuple[Claim, ...] = ()  # the problems of the paragraphs, with their words
    typed: tuple[tuple[str, str], ...] = ()  # your typed facts: ID and sentence
    left_out: tuple[str, ...] = ()  # your sentences that the writer has left out
    # When it was saved last. Not compared: two letters that say the same are equal.
    changed_at: datetime | None = field(default=None, compare=False)

    @property
    def etag(self) -> str:
        """A fingerprint of all that you approve. Another letter has another one.

        The version doesn't say which letter it is: if two windows write at the same
        time, both can save the same number.
        """
        seen = json.dumps([self.recipient, self.subject, self.text])
        return sha256(seen.encode()).hexdigest()[:16]

    @property
    def takes_decision(self) -> bool:
        """After a failed or stopped step the last text is still saved, if any.

        An unfinished run may still run in another window. Then your decision counts
        for the last text, and when the other window is done, its new letter waits
        for a review.
        """
        return self.status != "exported" and self.text != ""

    @property
    def takes_retry(self) -> bool:
        """A step failed or was stopped, so there is something left to do."""
        return self.status in ("failed", "unfinished")

    @property
    def has_address_from_ad(self) -> bool:
        """You haven't changed the company or its address yet, so you should check it.

        The BA sends only the place of work, and the company can be somewhere else.
        """
        if self.job is None or not (self.job.street or self.job.city):
            return False
        return list(self.recipient) == new_recipient(self.job)


@dataclass(frozen=True)
class TypedPlace:
    """The place of a typed fact: you have typed it into this letter."""

    kind: Literal["typed"] = "typed"
    employer: str = ""  # always empty, so that each place has the same fields


@dataclass(frozen=True)
class NamedFact:
    """A fact, so that you can compare it with your paragraph in a review."""

    text: str
    # None: your languages, or a run from before facts had one
    place: Place | TypedPlace | None


class UnknownRunError(Exception):
    def __init__(self, run_id: str) -> None:
        super().__init__(f"there is no run {run_id!r}")


class NoDecisionError(Exception):
    """The run can't take a decision. The message says what it takes instead."""

    def __init__(self, letter: Letter) -> None:
        if letter.status == "exported":
            reason = "is exported, not waiting for a decision"
        else:
            reason = "has no letter yet, retry or discard it"
        super().__init__(f"run {letter.run_id!r} {reason}")


class OutdatedError(Exception):
    """The decision is about another letter, so you haven't seen the last one."""

    def __init__(self) -> None:
        super().__init__("the letter has changed since you have seen it")


# Why an approval stops, for NotReviewedError.
_FACTS_CHANGED = "your facts have changed, and the check found a new problem"


class NotReviewedError(Exception):
    """The export would hold something that no review has shown you.

    For example letter 2, if you sent letter 1 back and pressed Ctrl+C before you saw
    letter 2. Or the heading, if older code saved the run: it had none. Or a problem
    that is there only since you have changed your facts.

    ``letter`` waits for its review now, so the next approval exports it.
    """

    def __init__(
        self, letter: Letter, reason: str = "you haven't reviewed all of it yet"
    ) -> None:
        super().__init__(
            f"version {letter.version} was not exported, because {reason}. Read it, "
            "then approve it again"
        )
        self.letter = letter


class ContactDetailsError(Exception):
    """A send back or an answer would give your contact details to the model.

    The message names the fields, never their values.
    """

    def __init__(self, where: str, fields: Iterable[str]) -> None:
        super().__init__(
            f"{where} holds your contact details ({', '.join(fields)}), and they must "
            "not go to a model. Take them out first"
        )


class NothingToRetryError(Exception):
    def __init__(self, letter: Letter) -> None:
        super().__init__(
            f"run {letter.run_id!r} is {letter.status}, there is nothing to retry"
        )


class StepError(Exception):
    """A step failed for a reason outside the code, so a retry can help.

    The message is the reason. ``letter`` shows where the run stands now.
    """

    def __init__(self, reason: str, letter: Letter) -> None:
        super().__init__(reason)
        self.letter = letter


class DataFolderError(Exception):
    """The folder for the saved runs can't be created."""


class LetterRuns:
    """Get one from ``open_runs``."""

    def __init__(
        self,
        graph: LetterGraph,
        saver: AsyncSqliteSaver,
        pick_writer: PickWriter,
        pick_signature: PickSignature,
        refresh: Refresh,
    ) -> None:
        self._graph = graph
        self._saver = saver
        self._pick_writer = pick_writer
        self._pick_signature = pick_signature
        self._refresh = refresh

    async def create(self, inputs: Inputs) -> Letter:
        """Saves a new run and doesn't write its letter yet. ``retry`` does that.

        So a letter that has to wait for others is not lost if the program stops. The
        run saves a copy of ``inputs``. Each decision replaces it.
        """
        run_id = uuid4().hex[:12]
        with tracing_context(enabled=False):
            # as_node=START: LangGraph takes the values as the start of the run. So its
            # next step is the draft.
            await self._graph.aupdate_state(
                _config(run_id), new_state(run_id, inputs), as_node=START
            )
        return await self.get(run_id)

    async def start(self, inputs: Inputs) -> Letter:
        """Drafts, checks and maybe corrects a new letter, up to its first review.

        Raises ``StepError``. The run is saved then too, so it can be retried.
        """
        letter = await self.create(inputs)
        return await self._run(letter.run_id, None)

    async def get(self, run_id: str) -> Letter:
        """Raises ``UnknownRunError``."""
        snapshot = await self._last_save(run_id)
        # A run saved by older code lacks the fields that came later. And its first
        # save had no values at all. If the process was killed right after that, there
        # is nothing else.
        values = cast(LetterState, snapshot.values)
        inputs = values.get("inputs")
        job = Job.model_validate(inputs["job"]) if inputs else None
        # A heading in the run replaces this one. Only an old run has none.
        heading: LetterState = {} if job is None else new_heading(job)
        state = new_state(run_id) | heading | values
        # Never show the saved error itself: after a bug its text can quote
        # values from me.toml.
        failed_steps = [task.name for task in snapshot.tasks if task.error is not None]
        status: Status
        if snapshot.interrupts:
            status = "waiting"
        elif state["path"]:
            status = "exported"
        elif failed_steps:
            status = "failed"
        else:
            status = "unfinished"
        return Letter(
            run_id=run_id,
            job=job,
            status=status,
            version=state["version"],
            text=state["text"],
            problems=tuple(state["problems"]),
            path=state["path"],
            recipient=tuple(state["recipient"]),
            subject=tuple(state["subject"]),
            paragraphs=tuple(map(Paragraph.model_validate, state["paragraphs"])),
            gaps=tuple(state["gaps"]),
            changed=tuple(state["changed"]),
            decided=state["decided"],
            failed_step=failed_steps[0] if status == "failed" else "",
            claims=tuple(map(Claim.model_validate, state["claims"])),
            typed=tuple(state["typed"].items()),
            left_out=tuple(state["typed"][fact_id] for fact_id in state["left_out"]),
            # LangGraph saves this time with each state.
            changed_at=datetime.fromisoformat(cast(str, snapshot.created_at)),
        )

    async def contact(self, letter: Letter) -> Contact | None:
        """Your contact details as the run has them. None if it has no inputs.

        Raises ``UnknownRunError``.
        """
        if letter.job is None:
            return None
        return (await self._saved_inputs(letter.run_id)).me.contact

    async def facts(self, letter: Letter) -> dict[str, NamedFact]:
        """All your facts by their ID, because a problem can name any of them.

        And the typed facts that the paragraphs name. From the run's own copy, because
        the check has compared the letter with these. Your ``me.toml`` can hold others
        by now.

        Not in ``get()``: that one also makes the list. It must not need your profile
        and your facts, or one run that newer code can't read would hide all others.

        Raises ``UnknownRunError``.
        """
        if not letter.text:
            return {}
        inputs = await self._saved_inputs(letter.run_id)
        texts = all_facts(inputs.me.facts, inputs.profile.languages)
        facts = {
            fact_id: NamedFact(text, inputs.me.places.get(fact_id))
            for fact_id, text in texts.items()
        }
        # Not those that you have deleted or changed since.
        named = {fact_id for part in letter.paragraphs for fact_id in part.facts}
        typed = {
            fact_id: NamedFact(text, TypedPlace())
            for fact_id, text in letter.typed
            if fact_id in named
        }
        return facts | typed

    async def pages(self, letter: Letter, *, fresh: bool) -> list[bytes]:
        """What an approval would export now, as one picture (SVG) for each page.

        Without your signature: only its space is there. There are no pictures before
        the first text. After the export they only tell how many pages there are: they
        have today's date, so show the PDF then.

        With ``fresh`` your files are loaded again, as an approval does it. Otherwise
        the contact details are the ones in the run, so a mistake in ``me.toml`` or in
        your profile doesn't matter.

        Raises ``UnknownRunError``, ``ExportError`` if the signature can't be used, and
        with ``fresh`` the errors of ``refresh``.
        """
        if not letter.text:
            return []
        inputs = await self._saved_inputs(letter.run_id)
        if fresh:
            inputs = self._refresh(inputs)
        whole = WholeLetter(
            contact=inputs.me.contact,
            recipient=letter.recipient,
            subject=letter.subject,
            text=letter.text,
            day=date.today(),
        )
        signature = self._pick_signature(inputs.job)
        return letter_pictures(whole, signed=signature is not None)

    async def decide(
        self,
        run_id: str,
        decision: Decision,
        *,
        etag: str | None = None,
        write: bool = True,
    ) -> Letter:
        """Raises ``UnknownRunError``, ``NoDecisionError`` or ``StepError``.

        The check has to come first, because LangGraph raises no error here: it
        starts an unknown run from the top and ignores the answer to a finished
        one.

        ``etag`` is the one of the letter that you have seen, if the caller knows it.
        If the letter is another one by now, this raises ``OutdatedError``.

        With ``write=False``, a send back only saves your comment, and ``retry`` writes
        the new letter. The other two decisions never write one.

        The run goes on with fresh inputs. If ``refresh`` raises an error, it
        passes through, and nothing is saved: the run is as it was. The same goes
        for the two checks of a send back: ``pick_writer`` can raise an error, and
        contact details raise ``ContactDetailsError``.

        A failed or stopped run goes back to the review first, with its last letter,
        and so does a run without a heading. An approval ends there with
        ``NotReviewedError`` if this letter or its heading is new. So does an approval
        after you have changed your facts, if the letter has a new problem now.
        """
        letter = await self.get(run_id)
        shown = letter.claims
        if not letter.takes_decision:
            raise NoDecisionError(letter)
        if etag is not None and etag != letter.etag:
            raise OutdatedError
        snapshot = await self._last_save(run_id)
        state = cast(LetterState, snapshot.values)
        saved = Inputs.model_validate(state["inputs"])
        inputs = self._refresh(saved)
        if decision.action == "send_back":
            # Only for its error. The step picks the writer that it uses.
            self._pick_writer(inputs.job)
            # Also the older copy, because the letter can still hold an old address.
            contacts = (inputs.me.contact, saved.me.contact)
            refuse_contact_details("the letter", letter.text, contacts)
            refuse_contact_details("your comment", decision.text, contacts)
        answer = Answer(**decision.model_dump(), inputs=inputs)
        unseen_heading = _lacks_heading(state)
        if letter.status != "waiting" or unseen_heading:
            letter = await self._back_to_review(run_id, state)
            unseen_letter = letter.version > letter.decided
            # Also if you name its etag. The run may have stopped before the check,
            # and then nothing has shown you the problems of this letter.
            if decision.action == "approve" and (unseen_letter or unseen_heading):
                raise NotReviewedError(letter)
            if decision.action == "approve" and _has_new(letter.claims, shown):
                if "check" in snapshot.next:
                    raise NotReviewedError(letter)  # nothing had checked your edit yet
                # A send back has loaded your new facts, and no writer has answered. So
                # the run has them already, and the comparison below finds no others.
                raise NotReviewedError(letter, _FACTS_CHANGED)
        # Not only for a waiting run: you can also correct a fact after a failed export.
        if decision.action == "approve" and _other_facts(saved, inputs):
            await self._stop_at_a_new_problem(run_id, inputs, shown)
        resume: Command[str] = Command(resume=answer.model_dump(mode="json"))
        return await self._run(run_id, resume, write=write)

    async def _stop_at_a_new_problem(
        self, run_id: str, inputs: Inputs, shown: Sequence[Claim]
    ) -> None:
        """Your facts have changed, and the letter can still say what they said before.

        ``shown`` are the problems that you have seen. Raises ``NotReviewedError`` if
        the check finds another one with the new ``inputs``. Otherwise it saves nothing,
        so the review still sees which files have changed.
        """
        state = cast(LetterState, (await self._last_save(run_id)).values)
        saved = Inputs.model_validate(state["inputs"])
        new_inputs: LetterState = {
            "inputs": inputs.model_dump(mode="json"),
            "changed": changed_files(saved, inputs),
        }
        state = state | new_inputs
        # Into the state too, although the check runs again: if that is stopped, the
        # letter still has its new problems.
        state = state | check_letter(state)
        if _has_new(map(Claim.model_validate, state["claims"]), shown):
            letter = await self._back_to_review(run_id, state)
            raise NotReviewedError(letter, _FACTS_CHANGED)

    async def retry(self, run_id: str) -> Letter:
        """Goes on at the step that failed or was stopped. Earlier steps don't rerun.

        Uses the saved inputs: only a new decision refreshes them.

        Raises ``UnknownRunError``, ``NothingToRetryError`` or ``StepError``. The
        check has to come first, because LangGraph does nothing for the other
        runs and raises no error.

        Raises ``NotReviewedError`` instead of an export if the run has no heading
        yet. The run then waits for its review.
        """
        letter = await self.get(run_id)
        if not letter.takes_retry:
            raise NothingToRetryError(letter)
        snapshot = await self._last_save(run_id)
        state = cast(LetterState, snapshot.values)
        if "export" in snapshot.next and _lacks_heading(state):
            raise NotReviewedError(await self._back_to_review(run_id, state))
        # None: no new input, go on from the last save. Don't pass an update
        # here: LangGraph keeps it if the retry fails, and the next one breaks.
        return await self._run(run_id, None)

    async def discard(self, run_id: str) -> None:
        """Deletes a run for good, whatever its status. An exported file stays.

        Raises ``UnknownRunError``. Asks the saver and not ``get()``, so that a
        run that newer code can't read any more can still be deleted.

        If another window is still working on the run, its next save brings the
        run back.
        """
        if await self._saver.aget_tuple(_config(run_id)) is None:
            raise UnknownRunError(run_id)
        await self._saver.adelete_thread(run_id)
        # A delete alone leaves the letter and the contact details readable in
        # the file. VACUUM writes the file anew, without them. PRAGMA
        # secure_delete is not enough: SQLite leaves old copies of rows that it
        # moved.
        # At first the new file is only in runs.db-wal, next to the old one. SQLite
        # puts it into runs.db when the last program closes the file, and the server
        # keeps it open for hours. The checkpoint does it at once.
        # The lock, because both fail while another query runs.
        async with (
            self._saver.lock,
            self._saver.conn.executescript("VACUUM; PRAGMA wal_checkpoint(TRUNCATE)"),
        ):
            pass

    async def all(self) -> list[Letter]:
        """Every run, also the exported ones, the last changed first."""
        letters = []
        for run_id in await self._run_ids():
            # Unknown: another window has deleted this run since we read its ID.
            with suppress(UnknownRunError):
                letters.append(await self.get(run_id))
        return letters

    async def pending(self) -> list[Letter]:
        """The runs that are not exported yet, the last changed first."""
        return [letter for letter in await self.all() if letter.status != "exported"]

    async def _run_ids(self) -> list[str]:
        """The IDs of all runs, the last changed first.

        With SQL, because ``alist()`` reads every save of every run, and each change of
        a letter adds a few. An ID of a save starts with its time, so they sort by it.
        """
        await self._saver.setup()  # a new file has no tables yet
        query = (
            "SELECT thread_id FROM checkpoints "
            "GROUP BY thread_id ORDER BY MAX(checkpoint_id) DESC"
        )
        async with self._saver.lock, self._saver.conn.execute(query) as cursor:
            return [run_id for (run_id,) in await cursor.fetchall()]

    async def _last_save(self, run_id: str) -> StateSnapshot:
        """Raises ``UnknownRunError``. LangGraph only returns an empty snapshot then."""
        snapshot = await self._graph.aget_state(_config(run_id))
        if snapshot.created_at is None:
            raise UnknownRunError(run_id)
        return snapshot

    async def _saved_inputs(self, run_id: str) -> Inputs:
        """The run's own copy. Raises ``UnknownRunError``."""
        state = cast(LetterState, (await self._last_save(run_id)).values)
        return Inputs.model_validate(state["inputs"])

    async def _back_to_review(self, run_id: str, state: LetterState) -> Letter:
        """Lets a run wait at its review again, with the last letter.

        For a failed or stopped run, for one that has no heading yet, and for one with
        a new problem because your facts have changed.

        ``as_node="draft"`` tells LangGraph to go on as if the draft had just
        finished. Not "check": if that step failed, it would be skipped, and the
        letter would reach the review without a check.

        ``state`` is the whole state from ``aget_state()``. LangGraph saves what a step
        returns a moment before it saves the whole run. If the run was stopped in
        between, an update of ``fixes`` alone would drop the new letter and take the
        old one.

        The update has its own ``task_id``. By default it takes the one of the step
        that was stopped. If the update is stopped halfway too, the values of both
        get mixed, and nothing can read the run any more.

        ``fixes`` is at its limit then, so that the check doesn't lead to a
        correction. Otherwise your decision would meet a letter that you have never
        seen.
        """
        with tracing_context(enabled=False):
            await self._graph.aupdate_state(
                _config(run_id),
                state | {"fixes": MAX_FIXES},
                as_node="draft",
                task_id=str(uuid4()),
            )
        return await self._run(run_id, None)

    async def _run(
        self, run_id: str, value: Command[str] | None, *, write: bool = True
    ) -> Letter:
        """Runs the steps up to the next review or the end.

        With ``write=False`` it ends before a new draft. All that came before is saved
        then, so a later call goes on with the draft.

        Raises ``StepError`` for the errors that a step announces. Any other
        exception is a bug and passes through with its traceback.

        If this is cancelled, it still waits until all is saved. Otherwise a save could
        come after a ``discard`` and bring the deleted run back.

        The only place that calls ``ainvoke``. With tracing on, LangGraph would
        send the letter to LangSmith.
        """
        call = object()
        _CALL.set(call)
        try:
            with tracing_context(enabled=False):
                await self._graph.ainvoke(
                    value,
                    _config(run_id),
                    version="v2",
                    interrupt_before=None if write else ["draft"],
                )
        except (WriterError, ExportError) as exc:
            raise StepError(str(exc), await self.get(run_id)) from exc
        except asyncio.CancelledError:
            await _until_all_is_saved(call)
            raise
        return await self.get(run_id)


async def _until_all_is_saved(call: object) -> None:
    """Waits for the saves that a cancelled call of ``_run`` has left behind.

    LangGraph saves in tasks of its own. It waits for them at its end, but not if it is
    cancelled there. Only their context still says to which call they belong.
    """
    saves = [
        task
        for task in asyncio.all_tasks()
        if task.get_context().get(_CALL) is call and task is not asyncio.current_task()
    ]
    if saves:
        await asyncio.wait(saves)


def _has_new(claims: Iterable[Claim], shown: Iterable[Claim]) -> bool:
    """A problem that the review hasn't shown you."""
    return not set(claims) <= set(shown)


def _other_facts(old: Inputs, new: Inputs) -> bool:
    """Not your contact details: they aren't in the text."""
    return (old.me.facts, old.me.places) != (new.me.facts, new.me.places)


def _lacks_heading(state: LetterState) -> bool:
    """Saved by older code. No review has shown the heading, because ``check`` adds it.

    Not ``Letter.subject``: ``get()`` already fills that in from the job ad.
    """
    return "subject" not in state


def refuse_contact_details(where: str, text: str, contacts: Sequence[Contact]) -> None:
    fields = {field for contact in contacts for field in contact.found_in(text)}
    if fields:
        raise ContactDetailsError(where, sorted(fields))


@asynccontextmanager
async def open_runs(
    db: Path,
    letters: Path,
    pick_writer: PickWriter,
    pick_signature: PickSignature,
    refresh: Refresh,
    report: Report,
) -> AsyncGenerator[LetterRuns]:
    """Opens the file with the saved runs. A missing file is created.

    ``report`` gets an event when the writer has to correct a letter. Raises
    ``DataFolderError``.
    """
    try:
        db.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise DataFolderError(str(exc)) from exc
    async with AsyncSqliteSaver.from_conn_string(str(db)) as saver:
        steps = LetterSteps(pick_writer, pick_signature, letters, report)
        yield LetterRuns(
            build_graph(steps, saver), saver, pick_writer, pick_signature, refresh
        )


def _config(run_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": run_id}}
