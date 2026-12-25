"""Saved runs: start, show, decide on, retry or discard one, and list the open ones."""

from collections.abc import AsyncGenerator, Callable, Iterable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from langsmith import tracing_context

from cover_letter_agent.export import ExportError
from cover_letter_agent.inputs.job import Job
from cover_letter_agent.inputs.load import Inputs
from cover_letter_agent.inputs.me import Contact
from cover_letter_agent.workflow.graph import LetterGraph, build_graph
from cover_letter_agent.workflow.state import (
    Answer,
    Decision,
    LetterState,
    new_state,
)
from cover_letter_agent.workflow.steps import MAX_FIXES, LetterSteps, Report
from cover_letter_agent.writer.types import Paragraph, PickWriter, WriterError

# failed: a step ended with an error.
# unfinished: no error, so it was stopped or killed, or it still runs in another window.
type Status = Literal["waiting", "exported", "failed", "unfinished"]

# Takes the inputs of a run and returns them as they are now. A function, so that
# this file doesn't need to know where your files are.
type Refresh = Callable[[Inputs], Inputs]


@dataclass(frozen=True)
class Letter:
    """A saved run: the current text and where it stands."""

    run_id: str
    job: Job | None  # None: the run was killed before its first step
    status: Status
    version: int
    text: str
    problems: tuple[str, ...]
    path: str  # of the exported file, empty before
    # Both empty after an edit and for a run saved before a model wrote the letters:
    paragraphs: tuple[Paragraph, ...] = ()  # with the facts of each
    gaps: tuple[str, ...] = ()  # what the ad asks for and no fact shows
    changed: tuple[str, ...] = ()  # "profile", "me": changed at the last decision
    decided: int = 0  # the version of your last decision, 0 before the first one
    failed_step: str = ""  # "draft", "check", "fix" or "export", only if it failed

    @property
    def takes_decision(self) -> bool:
        """After a failed or stopped step the last text is still saved, if any.

        An unfinished run may still run in another window. Then your decision counts
        for the last text, and when the other window is done, its new letter waits
        for a review.
        """
        return self.status != "exported" and self.text != ""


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


class NotReviewedError(Exception):
    """You approve a letter that is newer than your last decision.

    For example letter 2, if you sent letter 1 back and pressed Ctrl+C before you saw
    letter 2. ``letter`` waits for its review now, so the next approval exports it.

    A failed or stopped run from older code doesn't say which letter you decided on
    last. So it shows its letter first too.
    """

    def __init__(self, letter: Letter) -> None:
        super().__init__(
            f"version {letter.version} was not exported, because you haven't reviewed "
            "it yet. Read it, then approve it again"
        )
        self.letter = letter


class ContactDetailsError(Exception):
    """A send back would give your contact details to the model.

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
        refresh: Refresh,
    ) -> None:
        self._graph = graph
        self._saver = saver
        self._pick_writer = pick_writer
        self._refresh = refresh

    async def start(self, inputs: Inputs) -> Letter:
        """Drafts, checks and maybe corrects a new letter, up to its first review.

        The run saves a copy of ``inputs``. Each decision replaces it.
        Raises ``StepError``. The run is saved then too, so it can be retried.
        """
        run_id = uuid4().hex[:12]
        return await self._run(run_id, new_state(run_id, inputs))

    async def get(self, run_id: str) -> Letter:
        """Raises ``UnknownRunError``."""
        snapshot = await self._graph.aget_state(_config(run_id))
        if snapshot.created_at is None:
            raise UnknownRunError(run_id)
        # The first save of a run holds no values yet. If the process is killed
        # right after it, that is all there is. And a run saved by older code
        # lacks the fields that came later.
        state = new_state(run_id) | cast(LetterState, snapshot.values)
        inputs = state["inputs"]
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
            job=Job.model_validate(inputs["job"]) if inputs else None,
            status=status,
            version=state["version"],
            text=state["text"],
            problems=tuple(state["problems"]),
            path=state["path"],
            paragraphs=tuple(map(Paragraph.model_validate, state["paragraphs"])),
            gaps=tuple(state["gaps"]),
            changed=tuple(state["changed"]),
            decided=state["decided"],
            failed_step=failed_steps[0] if status == "failed" else "",
        )

    async def decide(self, run_id: str, decision: Decision) -> Letter:
        """Raises ``UnknownRunError``, ``NoDecisionError`` or ``StepError``.

        The check has to come first, because LangGraph raises no error here: it
        starts an unknown run from the top and ignores the answer to a finished
        one.

        The run goes on with fresh inputs. If ``refresh`` raises an error, it
        passes through, and nothing is saved: the run is as it was. The same goes
        for the two checks of a send back: ``pick_writer`` can raise an error, and
        contact details raise ``ContactDetailsError``.

        A failed or stopped run goes back to the review first, with its last letter.
        An approval ends there with ``NotReviewedError`` if this letter is new.
        """
        letter = await self.get(run_id)
        if not letter.takes_decision:
            raise NoDecisionError(letter)
        snapshot = await self._graph.aget_state(_config(run_id))
        saved = Inputs.model_validate(snapshot.values["inputs"])
        inputs = self._refresh(saved)
        if decision.action == "send_back":
            # Only for its error. The step picks the writer that it uses.
            self._pick_writer(inputs.job)
            # Also the older copy, because the letter can still hold an old address.
            contacts = (inputs.me.contact, saved.me.contact)
            _refuse_contact_details("the letter", letter.text, contacts)
            _refuse_contact_details("your comment", decision.text, contacts)
        answer = Answer(**decision.model_dump(), inputs=inputs)
        if letter.status != "waiting":
            state = cast(LetterState, snapshot.values)
            letter = await self._back_to_review(run_id, state)
            if decision.action == "approve" and letter.version > letter.decided:
                raise NotReviewedError(letter)
        return await self._run(run_id, Command(resume=answer.model_dump(mode="json")))

    async def retry(self, run_id: str) -> Letter:
        """Goes on at the step that failed or was stopped. Earlier steps don't rerun.

        Uses the saved inputs: only a new decision refreshes them.

        Raises ``UnknownRunError``, ``NothingToRetryError`` or ``StepError``. The
        check has to come first, because LangGraph does nothing for the other
        runs and raises no error.
        """
        letter = await self.get(run_id)
        if letter.status not in ("failed", "unfinished"):
            raise NothingToRetryError(letter)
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
        # moved. The lock, because VACUUM fails while another query runs.
        async with self._saver.lock, self._saver.conn.execute("VACUUM"):
            pass

    async def pending(self) -> list[Letter]:
        """The runs that are not exported yet, the last changed first."""
        # Read all IDs before the first get(): alist() holds the saver's lock
        # until it is done. It yields every save of a run, the newest first.
        saved_ids = [
            saved.config["configurable"]["thread_id"]
            async for saved in self._saver.alist(None)
        ]
        letters = [await self.get(run_id) for run_id in dict.fromkeys(saved_ids)]
        return [letter for letter in letters if letter.status != "exported"]

    async def _back_to_review(self, run_id: str, state: LetterState) -> Letter:
        """Lets a failed or stopped run wait at its review, with the last letter.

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
        self, run_id: str, value: LetterState | Command[str] | None
    ) -> Letter:
        """Runs the steps up to the next review or the end.

        Raises ``StepError`` for the errors that a step announces. Any other
        exception is a bug and passes through with its traceback.

        The only place that calls ``ainvoke``. With tracing on, LangGraph would
        send the letter to LangSmith.
        """
        try:
            with tracing_context(enabled=False):
                await self._graph.ainvoke(value, _config(run_id), version="v2")
        except (WriterError, ExportError) as exc:
            raise StepError(str(exc), await self.get(run_id)) from exc
        return await self.get(run_id)


def _refuse_contact_details(where: str, text: str, contacts: Sequence[Contact]) -> None:
    fields = {field for contact in contacts for field in contact.found_in(text)}
    if fields:
        raise ContactDetailsError(where, sorted(fields))


@asynccontextmanager
async def open_runs(
    db: Path, letters: Path, pick_writer: PickWriter, refresh: Refresh, report: Report
) -> AsyncGenerator[LetterRuns]:
    """Opens the file with the saved runs. A missing file is created.

    ``report`` gets some lines when the writer has to correct a letter. Raises
    ``DataFolderError``.
    """
    try:
        db.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise DataFolderError(str(exc)) from exc
    async with AsyncSqliteSaver.from_conn_string(str(db)) as saver:
        graph = build_graph(LetterSteps(pick_writer, letters, report), saver)
        yield LetterRuns(graph, saver, pick_writer, refresh)


def _config(run_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": run_id}}
