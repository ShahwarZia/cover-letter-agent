from pathlib import Path

import pytest
from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langsmith import tracing_context
from langsmith.utils import tracing_is_enabled

from cover_letter_agent.workflow.runs import (
    Letter,
    NotWaitingError,
    UnknownRunError,
    open_runs,
)
from cover_letter_agent.workflow.state import Decision
from cover_letter_agent.writer import LETTER, FakeWriter

pytestmark = pytest.mark.anyio

APPROVE = Decision(action="approve")
SEND_BACK = Decision(action="send_back", text="Bitte kürzer.")


class BrokenWriter:
    async def write(self, comment: str) -> str:
        raise RuntimeError("the writer broke")


class TracingWriter:
    """Records whether tracing is on while a step runs."""

    def __init__(self) -> None:
        self.tracing: list[object] = []

    async def write(self, comment: str) -> str:
        self.tracing.append(tracing_is_enabled())
        return "Text"


@pytest.fixture
def db(tmp_path: Path) -> Path:
    """Its folder doesn't exist yet, as on the first use."""
    return tmp_path / "data" / "runs.db"


@pytest.fixture
def letters(db: Path) -> Path:
    return db.parent / "letters"


async def test_a_run_waits_in_its_file_until_it_is_approved(
    db: Path, letters: Path
) -> None:
    async with open_runs(db, letters, FakeWriter()) as runs:
        waiting = await runs.start()
    assert waiting.status == "waiting"
    assert waiting.text == LETTER
    assert not letters.exists()

    # The broken writer shows that the approval needs no new draft.
    async with open_runs(db, letters, BrokenWriter()) as runs:
        assert await runs.get(waiting.run_id) == waiting
        exported = await runs.decide(waiting.run_id, APPROVE)
    assert exported.status == "exported"
    assert Path(exported.path).parent == letters
    assert Path(exported.path).read_text(encoding="utf-8") == LETTER

    # Plain values only: an object of ours would be saved with its module name.
    assert b"cover_letter_agent" not in db.read_bytes()


async def test_an_edited_letter_waits_again_with_its_problems(
    db: Path, letters: Path
) -> None:
    my_text = "Wort " * 401
    async with open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start()
        edited = await runs.decide(letter.run_id, Decision(action="edit", text=my_text))
    assert edited == Letter(
        run_id=letter.run_id,
        status="waiting",
        version=2,
        text=my_text,
        problems=("401 words, more than the limit of 400",),
        path="",
    )


async def test_an_unknown_run_is_refused_and_not_started(
    db: Path, letters: Path
) -> None:
    async with open_runs(db, letters, FakeWriter()) as runs:
        with pytest.raises(UnknownRunError, match="there is no run 'nope'"):
            await runs.get("nope")
        with pytest.raises(UnknownRunError):
            await runs.decide("nope", APPROVE)
        assert await runs.waiting() == []


async def test_a_second_approval_is_refused(db: Path, letters: Path) -> None:
    async with open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start()
        exported = await runs.decide(letter.run_id, APPROVE)
        with pytest.raises(NotWaitingError, match="is exported, not waiting"):
            await runs.decide(letter.run_id, APPROVE)
        assert await runs.get(letter.run_id) == exported


async def test_a_failed_step_leaves_the_run_unfinished(db: Path, letters: Path) -> None:
    async with open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start()

    async with open_runs(db, letters, BrokenWriter()) as runs:
        with pytest.raises(RuntimeError, match="the writer broke"):
            await runs.decide(letter.run_id, SEND_BACK)
        failed = await runs.get(letter.run_id)
        assert failed.status == "unfinished"
        assert failed.text == LETTER
        with pytest.raises(NotWaitingError, match="is unfinished, not waiting"):
            await runs.decide(letter.run_id, APPROVE)
    assert not letters.exists()


async def test_a_run_killed_at_its_start_does_not_break_the_list(
    db: Path, letters: Path
) -> None:
    """LangGraph's first save of a run holds no values yet."""
    db.parent.mkdir()
    async with AsyncSqliteSaver.from_conn_string(str(db)) as saver:
        await saver.aput(
            {"configurable": {"thread_id": "killed", "checkpoint_ns": ""}},
            empty_checkpoint(),
            {"source": "input", "step": -1},
            {},
        )

    async with open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start()
        assert (await runs.get("killed")).status == "unfinished"
        assert await runs.waiting() == [letter]


async def test_waiting_lists_the_last_changed_run_first(
    db: Path, letters: Path
) -> None:
    async with open_runs(db, letters, FakeWriter()) as runs:
        first = await runs.start()
        second = await runs.start()
        third = await runs.start()
        await runs.decide(third.run_id, APPROVE)
        first = await runs.decide(first.run_id, SEND_BACK)
        assert await runs.waiting() == [first, second]


async def test_tracing_is_off_in_every_step(db: Path, letters: Path) -> None:
    writer = TracingWriter()
    with tracing_context(enabled=True):
        assert tracing_is_enabled()  # or this test would prove nothing
        async with open_runs(db, letters, writer) as runs:
            letter = await runs.start()
            await runs.decide(letter.run_id, SEND_BACK)
    assert writer.tracing == [False, False]
