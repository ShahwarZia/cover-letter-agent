"""The queue that writes the letters in the background."""

import asyncio
import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
)
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from writing import (
    DRAFT,
    FALSE_DRAFT,
    WaitingWriter,
    open_runs_and_queue,
    until_all_are_done,
)

from cover_letter_agent.api.errors import NO_PDF, NO_SETTINGS
from cover_letter_agent.api.queue import Queued, Writing
from cover_letter_agent.events import AsksModel, Corrects, Event, NoAnswer
from cover_letter_agent.inputs.job import Job
from cover_letter_agent.inputs.load import Inputs, load_sample
from cover_letter_agent.llm.settings import SettingsError, load_settings
from cover_letter_agent.workflow.runs import (
    Letter,
    LetterRuns,
    NothingToRetryError,
    NotReviewedError,
    StepError,
    UnknownRunError,
)
from cover_letter_agent.workflow.state import Decision
from cover_letter_agent.writer.types import Writer, WriterError

pytestmark = pytest.mark.anyio

SAMPLE = load_sample()
LETTER = Letter(
    run_id="run",
    job=SAMPLE.job,
    status="waiting",
    version=1,
    text="Text",
    problems=(),
    path="",
)


@pytest.fixture
def writer() -> WaitingWriter:
    return WaitingWriter()


def _inputs(title: str) -> Inputs:
    job = SAMPLE.job.model_copy(update={"title": title})
    return SAMPLE.model_copy(update={"job": job})


async def test_the_letters_are_written_one_after_the_other(
    tmp_path: Path, writer: WaitingWriter
) -> None:
    async with open_runs_and_queue(tmp_path, lambda job: writer) as (runs, queue):
        a, b, c = [(await runs.create(_inputs(title))).run_id for title in "ABC"]

        start = datetime.now(UTC)
        for run_id in (a, b, c):
            queue.add(run_id)
        now = queue.states()[a]
        assert isinstance(now, Writing)
        assert start <= now.since <= datetime.now(UTC)
        assert queue.states() == {a: now, b: Queued(before=1), c: Queued(before=2)}

        assert await writer.asked.get() == "A"
        assert (await runs.get(b)).status == "unfinished"
        assert writer.asked.empty()

        writer.answers.put_nowait(DRAFT)
        assert await writer.asked.get() == "B"
        assert (await runs.get(a)).status == "waiting"
        then = queue.states()[b]
        assert isinstance(then, Writing)
        assert then.since > now.since
        assert queue.states() == {b: then, c: Queued(before=1)}

        writer.answers.put_nowait(DRAFT)
        writer.answers.put_nowait(DRAFT)
        await until_all_are_done(queue)
        assert [letter.status for letter in await runs.all()] == ["waiting"] * 3

        # The worker has ended, and the next letter starts it again.
        await runs.decide(a, Decision(action="send_back", text="Kürzer."), write=False)
        queue.add(a)
        writer.answers.put_nowait(DRAFT)
        await until_all_are_done(queue)
        assert (await runs.get(a)).version == 2


async def test_the_page_can_show_the_last_step(
    tmp_path: Path, writer: WaitingWriter
) -> None:
    async with open_runs_and_queue(tmp_path, lambda job: writer) as (runs, queue):
        a, b = [(await runs.create(_inputs(title))).run_id for title in "AB"]

        def step(run_id: str) -> Event | None:
            now = queue.states()[run_id]
            assert isinstance(now, Writing)
            return now.step

        queue.add(a)
        queue.add(b)
        await writer.asked.get()
        assert step(a) is None
        # The real writer reports what its models do.
        queue.report(AsksModel("first"))
        assert step(a) is None
        no_answer = NoAnswer("first", "HTTP 503", next_model="second")
        queue.report(no_answer)
        assert step(a) == no_answer

        writer.answers.put_nowait(FALSE_DRAFT)
        await writer.asked.get()
        corrects = step(a)
        assert isinstance(corrects, Corrects)
        queue.report(AsksModel("first"))
        assert step(a) == corrects

        writer.answers.put_nowait(DRAFT)
        assert await writer.asked.get() == "B"
        assert step(b) is None


async def test_a_failed_letter_keeps_its_reason_until_the_next_try(
    tmp_path: Path, writer: WaitingWriter, caplog: pytest.LogCaptureFixture
) -> None:
    async with open_runs_and_queue(tmp_path, lambda job: writer) as (runs, queue):
        run_id = (await runs.create(SAMPLE)).run_id
        queue.add(run_id)
        writer.answers.put_nowait(WriterError("no model gave a usable answer"))
        await until_all_are_done(queue)
        assert (await runs.get(run_id)).status == "failed"
        assert queue.reasons == {run_id: "no model gave a usable answer"}
        assert caplog.messages == []

        queue.add(run_id)
        assert queue.reasons == {}
        writer.answers.put_nowait(DRAFT)
        await until_all_are_done(queue)
        assert (await runs.get(run_id)).status == "waiting"
        assert queue.reasons == {}


async def test_only_the_terminal_says_which_setting_is_wrong(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """I can change ``.env`` while the server runs. The error names its path."""

    def pick_writer(job: Job) -> Writer:
        load_settings()
        raise AssertionError("there are no settings in the tests")

    with pytest.raises(SettingsError) as missing:
        load_settings()
    assert str(tmp_path) in str(missing.value)

    async with open_runs_and_queue(tmp_path, pick_writer) as (runs, queue):
        run_id = (await runs.create(SAMPLE)).run_id
        queue.add(run_id)
        await until_all_are_done(queue)
        assert (await runs.get(run_id)).status == "failed"
        assert queue.reasons == {run_id: NO_SETTINGS}
    assert caplog.messages == [str(missing.value)]


async def test_only_the_terminal_says_where_the_pdf_cant_be_written(
    tmp_path: Path, writer: WaitingWriter, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "letters").write_text("a file where the folder should be")
    writer.answers.put_nowait(DRAFT)
    async with open_runs_and_queue(tmp_path, lambda job: writer) as (runs, queue):
        run_id = (await runs.start(SAMPLE)).run_id
        with pytest.raises(StepError) as failed:
            await runs.decide(run_id, Decision(action="approve"))
        assert str(tmp_path) in str(failed.value)

        queue.add(run_id)
        await until_all_are_done(queue)
        assert queue.reasons == {run_id: NO_PDF}
    assert caplog.messages == [str(failed.value)]


@pytest.mark.parametrize(
    "error",
    [UnknownRunError("run"), NothingToRetryError(LETTER), NotReviewedError(LETTER)],
)
async def test_a_letter_that_i_have_changed_in_the_terminal_is_no_bug(
    error: Exception,
    tmp_path: Path,
    writer: WaitingWriter,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """While it waited in the queue. So it has another state now."""

    async def retry(self: LetterRuns, run_id: str) -> Letter:
        raise error

    monkeypatch.setattr(LetterRuns, "retry", retry)
    async with open_runs_and_queue(tmp_path, lambda job: writer) as (_, queue):
        queue.add("run")
        await until_all_are_done(queue)
        assert queue.reasons == {}
    assert caplog.messages == []


async def test_a_bug_in_one_letter_doesnt_stop_the_next_one(
    tmp_path: Path, writer: WaitingWriter, caplog: pytest.LogCaptureFixture
) -> None:
    """The page gets no reason, because the text of a bug can hold anything."""
    async with open_runs_and_queue(tmp_path, lambda job: writer) as (runs, queue):
        a, b = [(await runs.create(_inputs(title))).run_id for title in "AB"]
        queue.add(a)
        queue.add(b)
        bug = RuntimeError("the writer broke")
        writer.answers.put_nowait(bug)
        writer.answers.put_nowait(DRAFT)
        await until_all_are_done(queue)
        assert (await runs.get(a)).status == "failed"
        assert (await runs.get(b)).status == "waiting"
        assert queue.reasons == {}
    [record] = caplog.records
    assert record.getMessage() == f"a bug has stopped the letter of run {a}"
    assert record.levelno == logging.ERROR
    assert record.exc_info and record.exc_info[1] is bug  # so I see its traceback


async def test_a_removed_letter_is_not_written(
    tmp_path: Path, writer: WaitingWriter
) -> None:
    async with open_runs_and_queue(tmp_path, lambda job: writer) as (runs, queue):
        a, b, c = [(await runs.create(_inputs(title))).run_id for title in "ABC"]
        for run_id in (a, b, c):
            queue.add(run_id)
        assert await writer.asked.get() == "A"

        await queue.remove(b)
        assert list(queue.states()) == [a, c]
        assert writer.is_writing  # A goes on

        await queue.remove(a)
        assert not writer.is_writing
        [now] = queue.states().values()
        assert isinstance(now, Writing)  # C never looks as if it waited for another one
        assert await writer.asked.get() == "C"

        await queue.remove(c)
        assert queue.states() == {}
        assert [letter.status for letter in await runs.all()] == ["unfinished"] * 3

        queue.add(a)
        assert await writer.asked.get() == "A"


async def test_a_removed_letter_loses_its_reason(
    tmp_path: Path, writer: WaitingWriter
) -> None:
    async with open_runs_and_queue(tmp_path, lambda job: writer) as (runs, queue):
        run_id = (await runs.create(SAMPLE)).run_id
        queue.add(run_id)
        writer.answers.put_nowait(WriterError("no model gave a usable answer"))
        await until_all_are_done(queue)
        assert list(queue.reasons) == [run_id]
        await queue.remove(run_id)
        assert queue.reasons == {}


async def test_a_late_save_doesnt_bring_a_deleted_letter_back(
    tmp_path: Path, writer: WaitingWriter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """LangGraph saves in the background.

    Here all steps are done and only the saves are missing when I delete the letter.
    """
    may_save = asyncio.Event()
    aput = AsyncSqliteSaver.aput

    async def slow_aput(
        self: AsyncSqliteSaver,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        await may_save.wait()
        return await aput(self, config, checkpoint, metadata, new_versions)

    async with open_runs_and_queue(tmp_path, lambda job: writer) as (runs, queue):
        run_id = (await runs.create(SAMPLE)).run_id
        monkeypatch.setattr(AsyncSqliteSaver, "aput", slow_aput)
        queue.add(run_id)
        writer.answers.put_nowait(DRAFT)
        await asyncio.sleep(0.3)
        assert run_id in queue.states()

        asyncio.get_running_loop().call_later(0.1, may_save.set)
        await queue.remove(run_id)
        await runs.discard(run_id)
        await asyncio.sleep(0.1)
        assert await runs.all() == []


async def test_stop_waits_until_the_writing_has_ended(
    tmp_path: Path, writer: WaitingWriter
) -> None:
    """Otherwise the file with the runs is closed while the run still saves."""
    async with open_runs_and_queue(tmp_path, lambda job: writer) as (runs, queue):
        queue.add((await runs.create(SAMPLE)).run_id)
        await writer.asked.get()
        assert writer.is_writing
        await queue.stop()
        assert not writer.is_writing


async def test_a_server_that_has_written_no_letter_stops_too(
    tmp_path: Path, writer: WaitingWriter
) -> None:
    async with open_runs_and_queue(tmp_path, lambda job: writer) as (_, queue):
        assert queue.states() == {}
    assert writer.asked.empty()


@pytest.mark.parametrize("second_ctrl_c", [False, True])
async def test_no_letter_is_lost_if_the_server_stops(
    second_ctrl_c: bool, tmp_path: Path, writer: WaitingWriter
) -> None:
    """After a second Ctrl+C the app doesn't end in order. It is cancelled."""
    run_ids: list[str] = []
    ctrl_c = asyncio.Event()

    async def server() -> None:
        async with open_runs_and_queue(tmp_path, lambda job: writer) as (runs, queue):
            for title in "AB":
                run_ids.append((await runs.create(_inputs(title))).run_id)
                queue.add(run_ids[-1])
            await ctrl_c.wait()

    running = asyncio.create_task(server())
    assert await writer.asked.get() == "A"
    if second_ctrl_c:
        running.cancel()
    else:
        ctrl_c.set()
    await asyncio.wait([running])
    assert running.cancelled() == second_ctrl_c
    assert not writer.is_writing
    assert writer.asked.empty()  # B wasn't started any more

    async with open_runs_and_queue(tmp_path, lambda job: writer) as (runs, queue):
        for run_id in run_ids:
            assert (await runs.get(run_id)).status == "unfinished"
            queue.add(run_id)
            writer.answers.put_nowait(DRAFT)
        await until_all_are_done(queue)
        assert [letter.status for letter in await runs.all()] == ["waiting"] * 2
