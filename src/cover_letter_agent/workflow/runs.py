"""Saved runs: start one, look at it, decide on it, list the ones that wait."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from langsmith import tracing_context

from cover_letter_agent.inputs.job import Job
from cover_letter_agent.inputs.load import Inputs
from cover_letter_agent.workflow.graph import LetterGraph, build_graph
from cover_letter_agent.workflow.state import Decision, LetterState, new_state
from cover_letter_agent.workflow.steps import LetterSteps
from cover_letter_agent.writer import Writer

# unfinished: a step failed, the process was killed, or a step is still running.
type Status = Literal["waiting", "exported", "unfinished"]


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


class UnknownRunError(Exception):
    def __init__(self, run_id: str) -> None:
        super().__init__(f"there is no run {run_id!r}")


class NotWaitingError(Exception):
    def __init__(self, letter: Letter) -> None:
        super().__init__(
            f"run {letter.run_id!r} is {letter.status}, not waiting for a decision"
        )


class LetterRuns:
    """Get one from ``open_runs``."""

    def __init__(self, graph: LetterGraph, saver: AsyncSqliteSaver) -> None:
        self._graph = graph
        self._saver = saver

    async def start(self, inputs: Inputs) -> Letter:
        """Drafts and checks a new letter, up to its first review.

        The run saves a copy of ``inputs``, and every later draft uses that copy.
        """
        run_id = uuid4().hex[:12]
        await self._run(run_id, new_state(run_id, inputs))
        return await self.get(run_id)

    async def get(self, run_id: str) -> Letter:
        """Raises ``UnknownRunError``."""
        snapshot = await self._graph.aget_state(_config(run_id))
        if snapshot.created_at is None:
            raise UnknownRunError(run_id)
        # The first save of a run holds no values yet. If the process is killed
        # right after it, that is all there is.
        state = new_state(run_id) | cast(LetterState, snapshot.values)
        inputs = state["inputs"]
        status: Status
        if snapshot.interrupts:
            status = "waiting"
        elif state["path"]:
            status = "exported"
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
        )

    async def decide(self, run_id: str, decision: Decision) -> Letter:
        """Raises ``UnknownRunError`` or ``NotWaitingError``.

        The check has to come first, because LangGraph raises no error here: it
        starts an unknown run from the top and ignores the answer to a finished
        one.
        """
        letter = await self.get(run_id)
        if letter.status != "waiting":
            raise NotWaitingError(letter)
        await self._run(run_id, Command(resume=decision.model_dump()))
        return await self.get(run_id)

    async def waiting(self) -> list[Letter]:
        """The runs that wait for a decision, the last changed first."""
        # Read all IDs before the first get(): alist() holds the saver's lock
        # until it is done. It yields every save of a run, the newest first.
        saved_ids = [
            saved.config["configurable"]["thread_id"]
            async for saved in self._saver.alist(None)
        ]
        letters = [await self.get(run_id) for run_id in dict.fromkeys(saved_ids)]
        return [letter for letter in letters if letter.status == "waiting"]

    async def _run(self, run_id: str, value: LetterState | Command[str]) -> None:
        """Runs the steps up to the next review or the end.

        The only place that calls ``ainvoke``. With tracing on, LangGraph would
        send the letter to LangSmith.
        """
        with tracing_context(enabled=False):
            await self._graph.ainvoke(value, _config(run_id), version="v2")


@asynccontextmanager
async def open_runs(
    db: Path, letters: Path, writer: Writer
) -> AsyncGenerator[LetterRuns]:
    """Opens the file with the saved runs. A missing file is created."""
    db.parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(str(db)) as saver:
        yield LetterRuns(build_graph(LetterSteps(writer, letters), saver), saver)


def _config(run_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": run_id}}
