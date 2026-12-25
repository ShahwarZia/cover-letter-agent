import asyncio
import sqlite3
from contextlib import AbstractAsyncContextManager, closing
from dataclasses import replace
from pathlib import Path

import pytest
from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langsmith import tracing_context
from langsmith.utils import tracing_is_enabled
from pydantic import ValidationError

from cover_letter_agent.export import with_contact
from cover_letter_agent.inputs.job import Job
from cover_letter_agent.inputs.load import Inputs, load_sample
from cover_letter_agent.inputs.me import Me, MeError, Place
from cover_letter_agent.workflow.graph import build_graph
from cover_letter_agent.workflow.runs import (
    Letter,
    LetterRuns,
    NoDecisionError,
    NothingToRetryError,
    Refresh,
    StepError,
    UnknownRunError,
    open_runs,
)
from cover_letter_agent.workflow.state import Decision, new_state
from cover_letter_agent.workflow.steps import LetterSteps
from cover_letter_agent.writer import FakeWriter, LetterRequest, Writer, WriterError

pytestmark = pytest.mark.anyio

SAMPLE = load_sample()
APPROVE = Decision(action="approve")
SEND_BACK = Decision(action="send_back", text="Bitte kürzer.")


class BrokenWriter:
    """Has a bug: it raises something other than ``WriterError``."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error or RuntimeError("the writer broke")

    async def write(self, request: LetterRequest) -> str:
        raise self.error


class FailingWriter:
    """Gives no letter, as a hosted model that is overloaded."""

    async def write(self, request: LetterRequest) -> str:
        raise WriterError("the model answered with HTTP 503")


class SlowWriter:
    """Never finishes, so that a test can stop it."""

    def __init__(self) -> None:
        self.started = asyncio.Event()

    async def write(self, request: LetterRequest) -> str:
        self.started.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")  # pragma: no cover


class RecordingWriter:
    def __init__(self) -> None:
        self.requests: list[LetterRequest] = []

    async def write(self, request: LetterRequest) -> str:
        self.requests.append(request)
        return "Text"


class TracingWriter:
    """Records whether tracing is on while a step runs."""

    def __init__(self) -> None:
        self.tracing: list[object] = []

    async def write(self, request: LetterRequest) -> str:
        self.tracing.append(tracing_is_enabled())
        return "Text"


@pytest.fixture
def db(tmp_path: Path) -> Path:
    """Its folder doesn't exist yet, as on the first use."""
    return tmp_path / "data" / "runs.db"


@pytest.fixture
def letters(db: Path) -> Path:
    return db.parent / "letters"


def _same(inputs: Inputs) -> Inputs:
    return inputs


def _open_runs(
    db: Path, letters: Path, writer: Writer, refresh: Refresh = _same
) -> AbstractAsyncContextManager[LetterRuns]:
    """By default my files haven't changed."""
    return open_runs(db, letters, writer, refresh)


async def test_a_run_waits_in_its_file_until_it_is_approved(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        waiting = await runs.start(SAMPLE)
    assert waiting.status == "waiting"
    assert waiting.job == SAMPLE.job
    assert not letters.exists()

    # The broken writer shows that the approval needs no new draft.
    async with _open_runs(db, letters, BrokenWriter()) as runs:
        assert await runs.get(waiting.run_id) == waiting
        exported = await runs.decide(waiting.run_id, APPROVE)
    assert exported.status == "exported"
    assert Path(exported.path).parent == letters
    assert Path(exported.path).read_text(encoding="utf-8") == with_contact(
        SAMPLE.me.contact, waiting.text
    )

    # Plain values only: an object would be saved with the name of its module.
    # The Profile comes from job-match-agent.
    saved = db.read_bytes()
    assert b"cover_letter_agent" not in saved
    assert b"job_match_agent" not in saved


async def test_the_writer_gets_the_saved_inputs_without_the_contact_details(
    db: Path, letters: Path
) -> None:
    """Compares whole requests, so that a field added later must be added here too."""
    writer = RecordingWriter()
    async with _open_runs(db, letters, writer) as runs:
        letter = await runs.start(SAMPLE)
    # Only the file carries the inputs over to the second draft.
    async with _open_runs(db, letters, writer) as runs:
        await runs.decide(letter.run_id, SEND_BACK)

    first = LetterRequest(
        job=SAMPLE.job,
        skills=SAMPLE.profile.skills,
        languages=SAMPLE.profile.languages,
        facts=SAMPLE.me.facts,
        places=SAMPLE.me.places,
        comment="",
    )
    assert writer.requests == [first, replace(first, comment="Bitte kürzer.")]
    for value in SAMPLE.me.contact.model_dump().values():
        assert value not in repr(writer.requests)


async def test_a_run_saved_before_facts_had_a_place_still_works(
    db: Path, letters: Path
) -> None:
    old = new_state("old", SAMPLE)
    me = old["inputs"]["me"]
    assert isinstance(me, dict)
    del me["places"]
    db.parent.mkdir()
    async with AsyncSqliteSaver.from_conn_string(str(db)) as saver:
        graph = build_graph(LetterSteps(FakeWriter(), letters), saver)
        await graph.ainvoke(old, {"configurable": {"thread_id": "old"}}, version="v2")

    writer = RecordingWriter()
    async with _open_runs(db, letters, writer) as runs:
        await runs.decide("old", SEND_BACK)
        exported = await runs.decide("old", APPROVE)
    [request] = writer.requests
    assert request.facts == SAMPLE.me.facts
    assert request.places == {}
    assert exported.status == "exported"


def _my_new_files(inputs: Inputs) -> Inputs:
    """The job ad as it was, a new skill, a new fact and a new phone number."""
    contact = inputs.me.contact.model_copy(update={"phone": "030 23125999"})
    me = Me(
        contact=contact,
        facts={"F1": "Ich lerne Rust."},
        places={"F1": Place(kind="own_project")},
    )
    profile = inputs.profile.model_copy(update={"skills": ("Rust",)})
    return Inputs(job=inputs.job, profile=profile, me=me)


async def test_a_retry_uses_the_files_that_the_failed_decision_loaded(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
    async with _open_runs(db, letters, FailingWriter(), _my_new_files) as runs:
        with pytest.raises(StepError) as caught:
            await runs.decide(letter.run_id, SEND_BACK)
        assert caught.value.letter.changed == ("profile", "me")

    writer = RecordingWriter()
    async with _open_runs(db, letters, writer) as runs:
        retried = await runs.retry(letter.run_id)
        assert retried.changed == ("profile", "me")
        # Nothing has changed since then, so the next decision says so.
        exported = await runs.decide(letter.run_id, APPROVE)
    [request] = writer.requests
    assert request.job == SAMPLE.job
    assert request.skills == ("Rust",)
    assert request.facts == {"F1": "Ich lerne Rust."}
    assert request.places == {"F1": Place(kind="own_project")}
    assert exported.changed == ()
    assert "030 23125999" in Path(exported.path).read_text(encoding="utf-8")


@pytest.mark.parametrize("edit_first", [False, True])
async def test_an_export_uses_my_new_contact_details(
    edit_first: bool, db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
    async with _open_runs(db, letters, BrokenWriter(), _my_new_files) as runs:
        if edit_first:
            edit = Decision(action="edit", text="Mein Text")
            letter = await runs.decide(letter.run_id, edit)
            assert letter.changed == ("profile", "me")
        exported = await runs.decide(letter.run_id, APPROVE)
    assert Path(exported.path).read_text(encoding="utf-8") == with_contact(
        _my_new_files(SAMPLE).me.contact, letter.text
    )


async def test_if_a_file_cannot_be_used_the_run_still_waits(
    db: Path, letters: Path
) -> None:
    def broken(inputs: Inputs) -> Inputs:
        raise MeError("me.toml: contact.phone: is empty")

    async with _open_runs(db, letters, FakeWriter(), broken) as runs:
        letter = await runs.start(SAMPLE)
        for decision in (APPROVE, SEND_BACK, Decision(action="edit", text="Text")):
            with pytest.raises(MeError):
                await runs.decide(letter.run_id, decision)
            assert await runs.get(letter.run_id) == letter
    assert not letters.exists()


async def test_an_edited_letter_waits_again_with_its_problems(
    db: Path, letters: Path
) -> None:
    my_text = "Wort " * 401
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
        edited = await runs.decide(letter.run_id, Decision(action="edit", text=my_text))
    assert edited == Letter(
        run_id=letter.run_id,
        job=SAMPLE.job,
        status="waiting",
        version=2,
        text=my_text,
        problems=("401 words, more than the limit of 400",),
        path="",
    )


async def test_an_unknown_run_is_refused_and_not_started(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        with pytest.raises(UnknownRunError, match="there is no run 'nope'"):
            await runs.get("nope")
        with pytest.raises(UnknownRunError):
            await runs.decide("nope", APPROVE)
        with pytest.raises(UnknownRunError):
            await runs.retry("nope")
        with pytest.raises(UnknownRunError):
            await runs.discard("nope")
        assert await runs.pending() == []


async def test_a_second_approval_is_refused(db: Path, letters: Path) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
        exported = await runs.decide(letter.run_id, APPROVE)
        with pytest.raises(NoDecisionError, match="is exported, not waiting"):
            await runs.decide(letter.run_id, APPROVE)
        assert await runs.get(letter.run_id) == exported


async def test_a_failed_first_draft_can_be_retried(db: Path, letters: Path) -> None:
    async with _open_runs(db, letters, FailingWriter()) as runs:
        with pytest.raises(StepError, match="^the model answered with HTTP 503$") as e:
            await runs.start(SAMPLE)
        failed = e.value.letter
        assert (failed.status, failed.version, failed.text) == ("failed", 0, "")
        assert failed.job == SAMPLE.job
        with pytest.raises(NoDecisionError, match="no letter yet, retry or discard it"):
            await runs.decide(failed.run_id, APPROVE)
        # A retry can fail too, and the run can still be retried.
        with pytest.raises(StepError):
            await runs.retry(failed.run_id)

    async with _open_runs(db, letters, FakeWriter()) as runs:
        assert await runs.get(failed.run_id) == failed
        retried = await runs.retry(failed.run_id)
    assert (retried.status, retried.version) == ("waiting", 1)


async def test_a_retry_after_a_failed_send_back_keeps_the_comment(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
    async with _open_runs(db, letters, FailingWriter()) as runs:
        with pytest.raises(StepError) as caught:
            await runs.decide(letter.run_id, SEND_BACK)
        failed = replace(letter, status="failed", failed_step="draft")
        assert caught.value.letter == failed

    writer = RecordingWriter()
    async with _open_runs(db, letters, writer) as runs:
        retried = await runs.retry(letter.run_id)
    assert (retried.status, retried.version) == ("waiting", 2)
    assert [request.comment for request in writer.requests] == ["Bitte kürzer."]
    assert not letters.exists()


async def test_a_failed_export_needs_no_new_draft_and_no_new_approval(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
        letters.write_text("a file where the folder should be")
        with pytest.raises(StepError, match="File exists") as caught:
            await runs.decide(letter.run_id, APPROVE)
        failed = replace(letter, status="failed", failed_step="export")
        assert caught.value.letter == failed

    letters.unlink()
    # The broken writer shows that the retry asks for no draft.
    async with _open_runs(db, letters, BrokenWriter()) as runs:
        exported = await runs.retry(letter.run_id)
    assert exported.status == "exported"
    assert Path(exported.path).read_text(encoding="utf-8") == with_contact(
        SAMPLE.me.contact, letter.text
    )


@pytest.fixture
async def sent_back(db: Path, letters: Path) -> Letter:
    """The first letter of a run whose second draft failed."""
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
    async with _open_runs(db, letters, FailingWriter()) as runs:
        with pytest.raises(StepError):
            await runs.decide(letter.run_id, SEND_BACK)
    return letter


async def test_after_a_failed_send_back_the_last_letter_can_be_approved(
    sent_back: Letter, db: Path, letters: Path
) -> None:
    # The broken writer shows that this asks for no draft.
    async with _open_runs(db, letters, BrokenWriter(), _my_new_files) as runs:
        exported = await runs.decide(sent_back.run_id, APPROVE)
    assert (exported.status, exported.version) == ("exported", 1)
    assert Path(exported.path).read_text(encoding="utf-8") == with_contact(
        _my_new_files(SAMPLE).me.contact, sent_back.text
    )


async def test_after_a_failed_send_back_the_last_letter_can_be_edited(
    sent_back: Letter, db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, BrokenWriter()) as runs:
        edit = Decision(action="edit", text="Mein Text")
        edited = await runs.decide(sent_back.run_id, edit)
    assert edited == replace(sent_back, version=2, text="Mein Text")


async def test_a_letter_can_be_sent_back_again_after_a_failed_send_back(
    sent_back: Letter, db: Path, letters: Path
) -> None:
    again = Decision(action="send_back", text="Bitte länger.")
    async with _open_runs(db, letters, FailingWriter()) as runs:
        with pytest.raises(StepError) as caught:
            await runs.decide(sent_back.run_id, again)
        assert caught.value.letter.text == sent_back.text

    writer = RecordingWriter()
    async with _open_runs(db, letters, writer) as runs:
        letter = await runs.decide(sent_back.run_id, again)
    assert (letter.status, letter.version) == ("waiting", 2)
    assert [request.comment for request in writer.requests] == ["Bitte länger."]


async def test_if_a_file_cannot_be_used_a_failed_run_stays_failed(
    sent_back: Letter, db: Path, letters: Path
) -> None:
    def broken(inputs: Inputs) -> Inputs:
        raise MeError("me.toml: contact.phone: is empty")

    async with _open_runs(db, letters, FakeWriter(), broken) as runs:
        failed = await runs.get(sent_back.run_id)
        with pytest.raises(MeError):
            await runs.decide(sent_back.run_id, APPROVE)
        assert await runs.get(sent_back.run_id) == failed


async def test_a_letter_whose_check_failed_is_checked_before_a_decision(
    db: Path, letters: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(text: str) -> list[str]:
        raise RuntimeError("the check broke")

    long_text = Decision(action="edit", text="Wort " * 401)
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
        with monkeypatch.context() as patch:
            patch.setattr("cover_letter_agent.workflow.steps.find_problems", broken)
            with pytest.raises(RuntimeError):
                await runs.decide(letter.run_id, long_text)
            failed = await runs.get(letter.run_id)
            assert (failed.failed_step, failed.version) == ("check", 2)
            # The check still fails, so there is no decision without it.
            with pytest.raises(RuntimeError):
                await runs.decide(letter.run_id, APPROVE)
            assert await runs.get(letter.run_id) == failed
        exported = await runs.decide(letter.run_id, APPROVE)
    assert exported.status == "exported"
    assert exported.problems == ("401 words, more than the limit of 400",)


@pytest.mark.parametrize("bug", [RuntimeError("the writer broke"), TimeoutError()])
async def test_a_bug_is_no_step_error_but_the_run_can_be_retried(
    bug: Exception, db: Path, letters: Path
) -> None:
    """A TimeoutError is an OSError, which only the export may announce."""
    async with _open_runs(db, letters, BrokenWriter(bug)) as runs:
        with pytest.raises(type(bug)):
            await runs.start(SAMPLE)
        [failed] = await runs.pending()
        assert failed.status == "failed"

    async with _open_runs(db, letters, FakeWriter()) as runs:
        assert (await runs.retry(failed.run_id)).status == "waiting"


async def test_a_run_stopped_while_drafting_is_unfinished_and_can_be_retried(
    db: Path, letters: Path
) -> None:
    writer = SlowWriter()
    async with _open_runs(db, letters, writer) as runs:
        start = asyncio.create_task(runs.start(SAMPLE))
        await writer.started.wait()
        start.cancel()  # what Ctrl+C does
        with pytest.raises(asyncio.CancelledError):
            await start

    async with _open_runs(db, letters, FakeWriter()) as runs:
        [stopped] = await runs.pending()
        assert stopped.status == "unfinished"
        with pytest.raises(NoDecisionError, match="unfinished, retry or discard it"):
            await runs.decide(stopped.run_id, APPROVE)
        assert (await runs.retry(stopped.run_id)).status == "waiting"


async def test_a_waiting_or_exported_run_has_nothing_to_retry(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
        with pytest.raises(NothingToRetryError, match="is waiting, there is nothing"):
            await runs.retry(letter.run_id)
        assert await runs.get(letter.run_id) == letter

        await runs.decide(letter.run_id, APPROVE)
        with pytest.raises(NothingToRetryError, match="is exported, there is nothing"):
            await runs.retry(letter.run_id)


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

    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
        killed = await runs.get("killed")
        assert killed.status == "unfinished"
        assert killed.job is None
        assert letter in await runs.pending()
        assert killed in await runs.pending()


def _saved_bytes(db: Path) -> bytes:
    """All that is in runs.db, runs.db-wal and runs.db-shm."""
    return b"".join(file.read_bytes() for file in db.parent.glob("runs.db*"))


async def test_a_discarded_run_leaves_nothing_in_the_database(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        kept = await runs.start(SAMPLE)
        contact = SAMPLE.me.contact.model_copy(update={"phone": "030 23125999"})
        me = SAMPLE.me.model_copy(update={"contact": contact})
        letter = await runs.start(SAMPLE.model_copy(update={"me": me}))
        exported = await runs.decide(letter.run_id, APPROVE)
    assert b"030 23125999" in _saved_bytes(db)

    async with _open_runs(db, letters, FakeWriter()) as runs:
        await runs.discard(letter.run_id)
        with pytest.raises(UnknownRunError):
            await runs.get(letter.run_id)
        assert await runs.pending() == [kept]
    assert b"030 23125999" not in _saved_bytes(db)
    assert letter.run_id.encode() not in _saved_bytes(db)
    assert Path(exported.path).exists()


async def test_discard_also_removes_what_an_earlier_delete_left(
    db: Path, letters: Path
) -> None:
    """Fails without VACUUM on every machine.

    The test above doesn't: Ubuntu's SQLite has secure_delete on by default and
    overwrites deleted rows itself.
    """
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
    with closing(sqlite3.connect(db)) as connection:
        connection.execute("PRAGMA secure_delete = OFF")
        connection.execute("CREATE TABLE old AS SELECT 'left behind' AS text")
        connection.execute("DROP TABLE old")
        connection.commit()
    assert b"left behind" in _saved_bytes(db)

    async with _open_runs(db, letters, FakeWriter()) as runs:
        await runs.discard(letter.run_id)
    assert b"left behind" not in _saved_bytes(db)


async def test_a_run_that_newer_code_cannot_read_can_be_discarded(
    db: Path, letters: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class NewerJob(Job):
        added_without_a_default: str

    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
        monkeypatch.setattr("cover_letter_agent.workflow.runs.Job", NewerJob)
        with pytest.raises(ValidationError):
            await runs.get(letter.run_id)
        await runs.discard(letter.run_id)
        assert await runs.pending() == []


async def test_pending_lists_the_last_changed_run_first(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        first = await runs.start(SAMPLE)
        second = await runs.start(SAMPLE)
        third = await runs.start(SAMPLE)
        await runs.decide(third.run_id, APPROVE)
        first = await runs.decide(first.run_id, SEND_BACK)
        assert await runs.pending() == [first, second]


async def test_tracing_is_off_in_every_step(db: Path, letters: Path) -> None:
    writer = TracingWriter()
    with tracing_context(enabled=True):
        assert tracing_is_enabled()  # or this test would prove nothing
        async with _open_runs(db, letters, writer) as runs:
            letter = await runs.start(SAMPLE)
            await runs.decide(letter.run_id, SEND_BACK)
    assert writer.tracing == [False, False]
