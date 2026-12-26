"""Two moments in which a letter could look stopped, although it isn't.

``test_letters.py`` tests the rest of the desk over HTTP.
"""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from writing import DRAFT, WaitingWriter, open_runs_and_queue, until_all_are_done

from cover_letter_agent.api.desk import Desk, Idle, LetterSummary
from cover_letter_agent.api.queue import Writing
from cover_letter_agent.inputs.load import Inputs, load_sample
from cover_letter_agent.workflow.runs import Letter, LetterRuns

pytestmark = pytest.mark.anyio

SAMPLE = load_sample()

# Both ways to read a letter: alone and in the list.
type Read = Callable[[Desk, str], Awaitable[LetterSummary]]


async def _alone(desk: Desk, run_id: str) -> LetterSummary:
    return await desk.get(run_id)


async def _in_the_list(desk: Desk, run_id: str) -> LetterSummary:
    [letter] = await desk.all()
    assert letter.run_id == run_id
    return letter


@pytest.fixture
def writer() -> WaitingWriter:
    return WaitingWriter()


@pytest.mark.parametrize("read", [_alone, _in_the_list])
async def test_a_new_letter_never_looks_stopped(
    read: Read, tmp_path: Path, writer: WaitingWriter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """For a moment it is saved, but not in the queue yet."""
    create = LetterRuns.create
    reading: list[asyncio.Future[LetterSummary]] = []

    async def create_and_read(self: LetterRuns, inputs: Inputs) -> Letter:
        letter = await create(self, inputs)
        reading.append(asyncio.ensure_future(read(desk, letter.run_id)))
        await asyncio.sleep(0.1)  # enough to read it, if nothing stops that
        return letter

    monkeypatch.setattr(LetterRuns, "create", create_and_read)
    async with open_runs_and_queue(tmp_path, lambda job: writer) as (runs, queue):
        desk = Desk(runs, queue)
        await desk.start(SAMPLE)
        assert isinstance((await reading[0]).state, Writing)


@pytest.mark.parametrize("read", [_alone, _in_the_list])
async def test_a_letter_that_gets_ready_meanwhile_never_looks_stopped(
    read: Read, tmp_path: Path, writer: WaitingWriter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The queue doesn't wait for a request that reads the letter."""
    get = LetterRuns.get

    async def get_and_finish(self: LetterRuns, run_id: str) -> Letter:
        letter = await get(self, run_id)
        monkeypatch.setattr(LetterRuns, "get", get)
        writer.answers.put_nowait(DRAFT)
        await until_all_are_done(queue)
        return letter

    async with open_runs_and_queue(tmp_path, lambda job: writer) as (runs, queue):
        desk = Desk(runs, queue)
        run_id = (await desk.start(SAMPLE)).run_id
        await writer.asked.get()

        monkeypatch.setattr(LetterRuns, "get", get_and_finish)
        assert isinstance((await read(desk, run_id)).state, Writing)
        assert (await read(desk, run_id)).state == Idle(kind="review")
