import asyncio
import sqlite3
from collections.abc import Coroutine
from contextlib import AbstractAsyncContextManager, closing
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal

import pytest
from job_match_agent.profile import Language
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    empty_checkpoint,
)
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langsmith import tracing_context
from langsmith.utils import tracing_is_enabled
from pdfs import PNG, count_pictures, pdf_text, squeezed
from pydantic import ValidationError

from cover_letter_agent.claims.check import Claim
from cover_letter_agent.events import Corrects, Event, NotCorrected, Report
from cover_letter_agent.export.pdf import ExportError, WholeLetter, letter_pictures
from cover_letter_agent.heading import new_subject
from cover_letter_agent.inputs.job import Job
from cover_letter_agent.inputs.load import Inputs, load_sample
from cover_letter_agent.inputs.me import Contact, Me, MeError, Place
from cover_letter_agent.letter import (
    GREETING,
    INVITATION,
    as_in_letter,
    letter_text,
    only_paragraphs,
)
from cover_letter_agent.workflow.graph import build_graph
from cover_letter_agent.workflow.runs import (
    ContactDetailsError,
    Letter,
    LetterRuns,
    NamedFact,
    NoDecisionError,
    NothingToRetryError,
    NotReviewedError,
    OutdatedError,
    Refresh,
    StepError,
    TypedPlace,
    UnknownRunError,
    open_runs,
)
from cover_letter_agent.workflow.state import Decision, LetterState, new_state
from cover_letter_agent.workflow.steps import LetterSteps
from cover_letter_agent.writer.fake import FakeWriter
from cover_letter_agent.writer.prompt import with_facts
from cover_letter_agent.writer.types import (
    Draft,
    LetterRequest,
    Paragraph,
    Writer,
    WriterError,
)

pytestmark = pytest.mark.anyio

SAMPLE = load_sample()
APPROVE = Decision(action="approve")
SEND_BACK = Decision(action="send_back", text="Bitte kürzer.")
DRAFT = Draft(
    paragraphs=(
        Paragraph(facts=("F1", "F2"), text="Seit 2022 baue ich Webanwendungen."),
        Paragraph(facts=("F4",), text="Ich habe einen Bachelor."),
    ),
    gaps=("Kubernetes",),
)
FALSE_DRAFT = Draft(
    paragraphs=(
        Paragraph(facts=("F1", "F2"), text="Seit 2018 baue ich Webanwendungen."),
        Paragraph(facts=("F4",), text="Ich habe einen Bachelor."),
    ),
    gaps=(),
)
PROBLEM = "paragraph 1: the number 2018 is not in any fact of Muster Web"


def _in_letter(draft: Draft) -> tuple[Paragraph, ...]:
    """Its paragraphs as a run has them: below the salutation, down to the greeting."""
    texts = as_in_letter([paragraph.text for paragraph in draft.paragraphs])
    written = (
        Paragraph(facts=paragraph.facts, text=text)
        for paragraph, text in zip(draft.paragraphs, texts, strict=True)
    )
    return (*written, *_no_facts(INVITATION, GREETING))


def _typed(text: str) -> dict[str, Any]:  # Any: fields of different types
    """A letter that is one sentence of mine, which no fact shows."""
    return {
        "paragraphs": (Paragraph(facts=("T1",), text=text),),
        "typed": (("T1", text),),
    }


def _no_facts(*texts: str) -> tuple[Paragraph, ...]:
    return tuple(Paragraph(facts=(), text=text) for text in texts)


class BrokenWriter:
    """Has a bug: it raises something other than ``WriterError``."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error or RuntimeError("the writer broke")

    async def write(self, request: LetterRequest) -> Draft:
        raise self.error


class FailingWriter:
    """Gives no letter, as a hosted model that is overloaded."""

    async def write(self, request: LetterRequest) -> Draft:
        raise WriterError("the model answered with HTTP 503")


class SlowWriter:
    """Never finishes the letter after ``drafts``, so that a test can stop it."""

    def __init__(self, *drafts: Draft) -> None:
        self._drafts = list(drafts)
        self.started = asyncio.Event()

    async def write(self, request: LetterRequest) -> Draft:
        if self._drafts:
            return self._drafts.pop(0)
        self.started.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")  # pragma: no cover


async def _stop(work: Coroutine[None, None, Letter], writer: SlowWriter) -> None:
    """What Ctrl+C does while the writer works on its last letter."""
    task = asyncio.create_task(work)
    await writer.started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


class RecordingWriter:
    def __init__(self) -> None:
        self.requests: list[LetterRequest] = []

    async def write(self, request: LetterRequest) -> Draft:
        self.requests.append(request)
        return DRAFT


class AnsweringWriter:
    """Gives one answer for each request. One request more is an error."""

    def __init__(self, *answers: Draft | Exception) -> None:
        self._answers = list(answers)
        self.requests: list[LetterRequest] = []

    async def write(self, request: LetterRequest) -> Draft:
        self.requests.append(request)
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class TracingWriter:
    """Records whether tracing is on while a step runs."""

    def __init__(self) -> None:
        self.tracing: list[object] = []

    async def write(self, request: LetterRequest) -> Draft:
        self.tracing.append(tracing_is_enabled())
        return FALSE_DRAFT  # so that each draft also leads to a correction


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
    db: Path,
    letters: Path,
    writer: Writer,
    refresh: Refresh = _same,
    report: Report = print,
    signature: Path | None = None,
) -> AbstractAsyncContextManager[LetterRuns]:
    """One writer for every job ad. By default my files haven't changed."""
    return open_runs(
        db, letters, lambda job: writer, lambda job: signature, refresh, report
    )


def _assert_exported(
    exported: Letter, reviewed: Letter, contact: Contact = SAMPLE.me.contact
) -> None:
    """The PDF holds what the review showed, and these contact details."""
    pdf = pdf_text(Path(exported.path))
    for part in (contact.phone, *reviewed.recipient, *reviewed.subject, reviewed.text):
        assert squeezed(part) in pdf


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
    pdf = letters / waiting.run_id / "Anschreiben_Mara_Beispiel.pdf"
    assert exported.path == str(pdf)
    _assert_exported(exported, waiting)

    # Plain values only: an object would be saved with the name of its module.
    # The Profile comes from job-match-agent.
    saved = db.read_bytes()
    assert b"cover_letter_agent" not in saved
    assert b"job_match_agent" not in saved


async def test_a_run_saves_the_letter_with_its_facts_and_its_gaps(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, RecordingWriter()) as runs:
        letter = await runs.start(SAMPLE)
    async with _open_runs(db, letters, BrokenWriter()) as runs:
        assert await runs.get(letter.run_id) == letter
    assert letter.text == letter_text([part.text for part in DRAFT.paragraphs])
    assert letter.paragraphs == _in_letter(DRAFT)
    assert letter.gaps == DRAFT.gaps


async def test_a_new_letter_is_saved_before_it_is_written(
    db: Path, letters: Path
) -> None:
    """So it isn't lost if the program stops while it waits for its turn."""
    async with _open_runs(db, letters, BrokenWriter()) as runs:
        created = await runs.create(SAMPLE)
        assert await runs.all() == [created]
    assert (created.status, created.version, created.text) == ("unfinished", 0, "")
    assert created.job == SAMPLE.job
    assert created.subject == tuple(new_subject(SAMPLE.job))

    async with _open_runs(db, letters, RecordingWriter()) as runs:
        written = await runs.retry(created.run_id)
        at_once = await runs.start(SAMPLE)
    assert (written.status, written.version) == ("waiting", 1)
    assert written == replace(at_once, run_id=written.run_id)


async def test_a_send_back_is_saved_before_the_new_letter_is_written(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
    async with _open_runs(db, letters, BrokenWriter()) as runs:
        saved = await runs.decide(letter.run_id, SEND_BACK, write=False)
    assert saved == replace(letter, status="unfinished", decided=1)

    writer = RecordingWriter()
    async with _open_runs(db, letters, writer) as runs:
        written = await runs.retry(letter.run_id)
    assert (written.status, written.version) == ("waiting", 2)
    assert [request.comment for request in writer.requests] == ["Bitte kürzer."]


@pytest.mark.parametrize(
    ("decision", "status"),
    [(APPROVE, "exported"), (Decision(action="edit", text="Mein Text"), "waiting")],
)
async def test_the_other_decisions_leave_nothing_to_write_later(
    decision: Decision, status: str, db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
        decided = await runs.decide(letter.run_id, decision, write=False)
    assert decided.status == status


async def test_a_review_shows_the_facts_that_the_letter_names(
    db: Path, letters: Path
) -> None:
    """With their text and their place, so that I can compare them with the letter."""
    draft = Draft(
        paragraphs=(
            Paragraph(facts=("F4", "F1"), text="Ich habe einen Bachelor."),
            # Not every service keeps the model from making up an ID.
            Paragraph(facts=("L1", "F1", "F99"), text="Ich spreche Englisch."),
        ),
        gaps=(),
    )
    async with _open_runs(db, letters, AnsweringWriter(draft, draft)) as runs:
        letter = await runs.start(SAMPLE)
        assert "paragraph 2: there is no fact F99" in letter.problems
        # All my facts, also those that the letter doesn't name. F99 is no fact.
        facts = await runs.facts(letter)
        assert set(facts) == {*SAMPLE.me.facts, "L1"}
        assert facts["F1"] == NamedFact(
            SAMPLE.me.facts["F1"], Place(kind="work", employer="Muster Web GmbH")
        )
        assert facts["L1"] == NamedFact(
            "Sprachen: Deutsch fließend, Englisch sehr gut", None
        )
        # A typed fact comes on top of mine.
        edit = Decision(action="edit", text="Mein Text")
        facts = await runs.facts(await runs.decide(letter.run_id, edit))
        assert facts.pop("T1") == NamedFact("Mein Text", TypedPlace())
        assert set(facts) == {*SAMPLE.me.facts, "L1"}
        # Another window can delete the run while this one still has the letter.
        await runs.discard(letter.run_id)
        with pytest.raises(UnknownRunError):
            await runs.facts(letter)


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
        languages=SAMPLE.profile.languages,
        facts=SAMPLE.me.facts,
        places=SAMPLE.me.places,
        previous="",
        comment="",
        problems=(),
    )
    previous = "seit 2022 baue ich Webanwendungen.\n\nIch habe einen Bachelor."
    second = replace(first, previous=previous, comment="Bitte kürzer.")
    assert writer.requests == [first, second]
    for value in SAMPLE.me.contact.model_dump().values():
        assert value not in repr(writer.requests)


async def test_the_writer_corrects_a_letter_with_a_problem(
    db: Path, letters: Path
) -> None:
    writer = AnsweringWriter(FALSE_DRAFT, DRAFT)
    events: list[Event] = []
    async with _open_runs(db, letters, writer, report=events.append) as runs:
        letter = await runs.start(SAMPLE)
    assert (letter.status, letter.version, letter.problems) == ("waiting", 2, ())
    assert letter.text == letter_text([part.text for part in DRAFT.paragraphs])
    assert (letter.paragraphs, letter.gaps) == (_in_letter(DRAFT), DRAFT.gaps)

    draft, correction = writer.requests
    # Without the invitation and the greeting: the writer doesn't write them.
    previous = with_facts(_in_letter(FALSE_DRAFT)[:2])
    assert correction == replace(draft, previous=previous, problems=(PROBLEM,))
    assert events == [Corrects(version=1, problems=(PROBLEM,))]


async def test_a_letter_of_two_pages_goes_back_without_my_contact_details(
    db: Path, letters: Path
) -> None:
    """The check needs them to count the pages, but the writer gets only the number."""
    long_text = Paragraph(facts=("F1",), text="Ich baue Webanwendungen.\n" * 40)
    writer = AnsweringWriter(Draft(paragraphs=(long_text,), gaps=()), DRAFT)
    async with _open_runs(db, letters, writer) as runs:
        letter = await runs.start(SAMPLE)
    assert (letter.version, letter.problems) == (2, ())
    _, correction = writer.requests
    assert correction.problems == ("the letter needs 2 pages",)
    for value in SAMPLE.me.contact.model_dump().values():
        assert value not in repr(writer.requests)


async def test_each_new_draft_is_corrected_only_once(db: Path, letters: Path) -> None:
    writer = AnsweringWriter(FALSE_DRAFT, FALSE_DRAFT, FALSE_DRAFT, DRAFT)
    async with _open_runs(db, letters, writer) as runs:
        letter = await runs.start(SAMPLE)
        assert (letter.status, letter.version) == ("waiting", 2)
        assert letter.problems == (PROBLEM,)
        letter = await runs.decide(letter.run_id, SEND_BACK)
        assert (letter.status, letter.version, letter.problems) == ("waiting", 4, ())
    # A correction doesn't get my comment, because the new draft has followed it.
    comments = [request.comment for request in writer.requests]
    assert comments == ["", "", "Bitte kürzer.", ""]


async def test_if_the_writer_cannot_correct_a_letter_it_waits_with_its_problems(
    db: Path, letters: Path
) -> None:
    writer = AnsweringWriter(FALSE_DRAFT, WriterError("HTTP 503"))
    events: list[Event] = []
    async with _open_runs(db, letters, writer, report=events.append) as runs:
        letter = await runs.start(SAMPLE)
        assert (letter.status, letter.version) == ("waiting", 1)
        assert letter.paragraphs == _in_letter(FALSE_DRAFT)
        assert letter.problems == (PROBLEM,)
        claim = Claim(
            paragraph=1,
            words="2018",
            reason="the number 2018 is not in any fact of Muster Web",
        )
        assert letter.claims == (claim,)
        assert events[-1] == NotCorrected(version=1, reason="HTTP 503")
        exported = await runs.decide(letter.run_id, APPROVE)
    assert (exported.status, exported.version) == ("exported", 1)


@pytest.fixture
async def not_corrected(db: Path, letters: Path) -> Letter:
    """Its correction ended with a bug."""
    writer = AnsweringWriter(FALSE_DRAFT, RuntimeError("the writer broke"))
    async with _open_runs(db, letters, writer) as runs:
        with pytest.raises(RuntimeError):
            await runs.start(SAMPLE)
        [failed] = await runs.pending()
    assert (failed.status, failed.failed_step) == ("failed", "fix")
    assert (failed.version, failed.paragraphs) == (1, _in_letter(FALSE_DRAFT))
    return failed


async def test_a_retry_after_a_bug_in_the_correction_corrects_the_letter(
    not_corrected: Letter, db: Path, letters: Path
) -> None:
    writer = RecordingWriter()
    async with _open_runs(db, letters, writer) as runs:
        retried = await runs.retry(not_corrected.run_id)
    assert (retried.status, retried.version, retried.problems) == ("waiting", 2, ())
    assert [request.problems for request in writer.requests] == [(PROBLEM,)]


async def test_an_approval_after_a_bug_in_the_correction_first_shows_the_letter(
    not_corrected: Letter, db: Path, letters: Path
) -> None:
    writer = RecordingWriter()
    async with _open_runs(db, letters, writer) as runs:
        with pytest.raises(NotReviewedError) as caught:
            await runs.decide(not_corrected.run_id, APPROVE)
        shown = caught.value.letter
        assert shown == replace(not_corrected, status="waiting", failed_step="")
        exported = await runs.decide(not_corrected.run_id, APPROVE)
    assert writer.requests == []
    _assert_exported(exported, not_corrected)


@pytest.mark.parametrize("names_it", [False, True])
async def test_an_approval_never_exports_a_letter_that_i_have_not_reviewed(
    names_it: bool, db: Path, letters: Path
) -> None:
    """I send letter 1 back and press Ctrl+C while the model corrects letter 2.

    The web page names the letter that it shows me. That is no review yet: if the
    program stops a bit earlier, before the check, the page can't show me the problems.
    """
    writer = SlowWriter(DRAFT, FALSE_DRAFT)
    async with _open_runs(db, letters, writer) as runs:
        first = await runs.start(SAMPLE)
        await _stop(runs.decide(first.run_id, SEND_BACK), writer)

    # The broken writer shows that neither approval asks for a letter.
    async with _open_runs(db, letters, BrokenWriter()) as runs:
        [stopped] = await runs.pending()
        assert (stopped.status, stopped.version) == ("unfinished", 2)
        etag = stopped.etag if names_it else None
        with pytest.raises(NotReviewedError, match="^version 2 was not exp") as caught:
            await runs.decide(first.run_id, APPROVE, etag=etag)
        assert not letters.exists()
        shown = caught.value.letter
        assert shown == replace(stopped, status="waiting")
        assert shown.paragraphs == _in_letter(FALSE_DRAFT)
        assert shown.problems == (PROBLEM,)

        exported = await runs.decide(first.run_id, APPROVE, etag=etag)
    _assert_exported(exported, shown)


@pytest.mark.parametrize(
    "decision", [APPROVE, SEND_BACK, Decision(action="edit", text="Mein Text")]
)
async def test_a_decision_on_an_older_letter_changes_nothing(
    decision: Decision, db: Path, letters: Path
) -> None:
    """The page in one tab still shows letter 1, and I have sent it back in another."""
    async with _open_runs(db, letters, FakeWriter()) as runs:
        first = await runs.start(SAMPLE)
        second = await runs.decide(first.run_id, SEND_BACK, etag=first.etag)
        with pytest.raises(OutdatedError, match="changed since you have seen it"):
            await runs.decide(first.run_id, decision, etag=first.etag)
        assert await runs.get(first.run_id) == second
        assert not letters.exists()

        decided = await runs.decide(first.run_id, decision, etag=second.etag)
    assert decided != second


class EditedMeanwhile:
    """While it writes letter 2, I edit letter 1 in another window."""

    def __init__(self, db: Path, letters: Path, run_id: str) -> None:
        self._db, self._letters, self._run_id = db, letters, run_id
        self.edited: Letter | None = None

    async def write(self, request: LetterRequest) -> Draft:
        async with _open_runs(self._db, self._letters, BrokenWriter()) as runs:
            edit = Decision(action="edit", text="Mein Text")
            self.edited = await runs.decide(self._run_id, edit)
        return DRAFT


async def test_two_windows_can_save_the_same_version_but_not_the_same_etag(
    db: Path, letters: Path
) -> None:
    """The page shows my text. The other letter must not go out with my click."""
    async with _open_runs(db, letters, FakeWriter()) as runs:
        first = await runs.start(SAMPLE)
        await runs.decide(first.run_id, SEND_BACK, write=False)
    other_window = EditedMeanwhile(db, letters, first.run_id)
    async with _open_runs(db, letters, other_window) as runs:
        written = await runs.retry(first.run_id)
        mine = other_window.edited
        assert mine is not None
        assert (written.version, mine.version) == (2, 2)
        assert written.text != mine.text
        with pytest.raises(OutdatedError):
            await runs.decide(first.run_id, APPROVE, etag=mine.etag)
    assert not letters.exists()


def test_the_heading_belongs_to_the_etag() -> None:
    letter = Letter("run", None, "waiting", 1, "Text", (), "")
    others = (
        replace(letter, text="Anderer Text"),
        replace(letter, recipient=("Muster AG",)),
        replace(letter, subject=("Bewerbung",)),
    )
    assert len({letter.etag, *(other.etag for other in others)}) == 4
    assert replace(letter, version=2).etag == letter.etag


async def test_a_run_stopped_right_after_a_step_goes_on_with_what_show_prints(
    db: Path, letters: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """LangGraph saves what a step returns, and a moment later the whole run.

    If I press Ctrl+C in between, ``show`` prints letter 2. Then an approval must not
    go back to letter 1 and export it.
    """
    save = AsyncSqliteSaver.aput

    async def stopped_before_letter_2(
        self: AsyncSqliteSaver,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        if checkpoint["channel_values"].get("version") == 2:
            raise RuntimeError("stopped")
        return await save(self, config, checkpoint, metadata, new_versions)

    async with _open_runs(db, letters, FakeWriter()) as runs:
        first = await runs.start(SAMPLE)
        with monkeypatch.context() as patch:
            patch.setattr(AsyncSqliteSaver, "aput", stopped_before_letter_2)
            with pytest.raises(RuntimeError, match="stopped"):
                await runs.decide(first.run_id, SEND_BACK)
            second = await runs.get(first.run_id)
            # The approval is stopped too, on the way back to the review.
            with pytest.raises(RuntimeError, match="stopped"):
                await runs.decide(first.run_id, APPROVE)
            assert await runs.pending() == [second]
        assert (second.status, second.version, second.decided) == ("unfinished", 2, 1)
        assert "Bitte kürzer." in second.text

        with pytest.raises(NotReviewedError) as caught:
            await runs.decide(first.run_id, APPROVE)
        assert caught.value.letter == replace(second, status="waiting")


@pytest.mark.parametrize("action", ["edit", "send_back"])
async def test_the_other_decisions_take_a_letter_that_i_have_not_reviewed(
    action: Literal["edit", "send_back"], db: Path, letters: Path
) -> None:
    """Both lead to a new review, so nothing is exported that I haven't seen."""
    writer = SlowWriter(FALSE_DRAFT)
    async with _open_runs(db, letters, writer) as runs:
        await _stop(runs.start(SAMPLE), writer)
    async with _open_runs(db, letters, RecordingWriter()) as runs:
        [stopped] = await runs.pending()
        assert (stopped.status, stopped.version) == ("unfinished", 1)
        decision = Decision(action=action, text="Mein Text")
        decided = await runs.decide(stopped.run_id, decision)
        assert (decided.status, decided.version) == ("waiting", 2)
        exported = await runs.decide(stopped.run_id, APPROVE)
    assert exported.text == decided.text


class OldSteps(LetterSteps):
    """From before a model wrote the letters: a draft was only a text."""

    async def draft(self, state: LetterState) -> LetterState:
        return {"text": "Alter Brief", "version": 1}

    async def check(self, state: LetterState) -> LetterState:
        return {"problems": []}


class OldStepsWithABug(OldSteps):
    async def check(self, state: LetterState) -> LetterState:
        raise RuntimeError("the check broke")


class OldStepsWithAFullDisk(OldSteps):
    """I have approved the letter, and then its export failed."""

    async def review(self, state: LetterState) -> LetterState:
        return {"action": "approve"}

    async def export(self, state: LetterState) -> LetterState:
        raise ExportError("No space left on device")


async def _save_old_run(db: Path, letters: Path, steps: type[OldSteps]) -> None:
    """It lacks every field that a run, the job ad or ``me.toml`` got later."""
    old = new_state("old", SAMPLE)
    job, me = old["inputs"]["job"], old["inputs"]["me"]
    assert isinstance(job, dict) and isinstance(me, dict)
    del job["street"], job["city"], me["places"]
    del old["paragraphs"], old["gaps"], old["fixes"], old["decided"]
    del old["recipient"], old["subject"]
    db.parent.mkdir()
    async with AsyncSqliteSaver.from_conn_string(str(db)) as saver:
        old_steps = steps(lambda job: FakeWriter(), lambda job: None, letters, print)
        graph = build_graph(old_steps, saver)
        await graph.ainvoke(old, {"configurable": {"thread_id": "old"}}, version="v2")


async def test_a_failed_run_saved_by_older_code_first_shows_its_letter(
    db: Path, letters: Path
) -> None:
    """It doesn't say whether I have reviewed the letter."""
    with pytest.raises(RuntimeError):
        await _save_old_run(db, letters, OldStepsWithABug)
    async with _open_runs(db, letters, BrokenWriter()) as runs:
        with pytest.raises(NotReviewedError) as caught:
            await runs.decide("old", APPROVE)
        assert (caught.value.letter.status, caught.value.letter.text) == (
            "waiting",
            "Alter Brief",
        )
        assert (await runs.decide("old", APPROVE)).status == "exported"


async def test_a_run_saved_by_older_code_shows_its_heading_before_an_export(
    db: Path, letters: Path
) -> None:
    """I have reviewed the text, but older code had no heading that I could review."""
    await _save_old_run(db, letters, OldSteps)
    async with _open_runs(db, letters, BrokenWriter()) as runs:
        [old] = await runs.pending()
        assert old.status == "waiting"
        assert old.recipient == ("Beispiel Software GmbH",)
        assert old.subject == tuple(new_subject(SAMPLE.job))
        with pytest.raises(NotReviewedError) as caught:
            await runs.decide("old", APPROVE)
        # The check has run now, so it has its paragraphs too.
        assert caught.value.letter == replace(old, **_typed("Alter Brief"))
        assert not letters.exists()
        assert (await runs.decide("old", APPROVE)).status == "exported"


async def test_a_retry_of_an_old_export_first_shows_the_heading_too(
    db: Path, letters: Path
) -> None:
    with pytest.raises(ExportError):
        await _save_old_run(db, letters, OldStepsWithAFullDisk)
    async with _open_runs(db, letters, BrokenWriter()) as runs:
        [failed] = await runs.pending()
        assert (failed.status, failed.failed_step) == ("failed", "export")
        with pytest.raises(NotReviewedError) as caught:
            await runs.retry("old")
        assert caught.value.letter == replace(
            failed,
            status="waiting",
            failed_step="",
            **_typed("Alter Brief"),
        )
        assert not letters.exists()
        assert (await runs.decide("old", APPROVE)).status == "exported"


async def test_a_run_saved_by_older_code_still_works(db: Path, letters: Path) -> None:
    await _save_old_run(db, letters, OldSteps)
    async with _open_runs(db, letters, FailingWriter()) as runs:
        [letter] = await runs.pending()
        assert (letter.text, letter.paragraphs, letter.gaps) == ("Alter Brief", (), ())
        # All the facts of the run, without places, because it had none.
        facts = await runs.facts(letter)
        assert {fact.place for fact in facts.values()} == {None}
        assert letter.job == SAMPLE.job.model_copy(update={"street": "", "city": ""})
        with pytest.raises(StepError):
            await runs.decide("old", SEND_BACK)

    writer = RecordingWriter()
    async with _open_runs(db, letters, writer) as runs:
        # After the failure this checks the old letter first.
        await runs.decide("old", SEND_BACK, write=False)
        assert writer.requests == []
        sent_back = await runs.retry("old")
        assert sent_back.paragraphs == _in_letter(DRAFT)
        facts = await runs.facts(sent_back)
        assert facts["F1"] == NamedFact(SAMPLE.me.facts["F1"], None)  # it had no places
        exported = await runs.decide("old", APPROVE)
    [request] = writer.requests
    assert request.facts == SAMPLE.me.facts
    assert request.places == {}
    assert request.previous == "Alter Brief"
    assert exported.status == "exported"


def _my_new_phone(inputs: Inputs) -> Inputs:
    """All as it was, only with a new phone number."""
    contact = inputs.me.contact.model_copy(update={"phone": "030 23125999"})
    return inputs.model_copy(
        update={"me": inputs.me.model_copy(update={"contact": contact})}
    )


def _my_new_files(inputs: Inputs) -> Inputs:
    """The job ad as it was, a new language, a new fact and a new phone number."""
    me = Me(
        contact=_my_new_phone(inputs).me.contact,
        facts={"F1": "Ich lerne Rust."},
        places={"F1": Place(kind="own_project")},
    )
    spanish = Language(language="Spanisch", level="A2")
    profile = inputs.profile.model_copy(update={"languages": (spanish,)})
    return Inputs(job=inputs.job, profile=profile, me=me)


async def test_if_the_writer_is_not_ready_a_send_back_saves_nothing(
    db: Path, letters: Path
) -> None:
    def not_ready(job: Job) -> Writer:
        assert job == SAMPLE.job
        raise RuntimeError("there is no .env")

    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
    async with open_runs(
        db, letters, not_ready, lambda job: None, _same, print
    ) as runs:
        with pytest.raises(RuntimeError, match="there is no .env"):
            await runs.decide(letter.run_id, SEND_BACK)
        assert await runs.get(letter.run_id) == letter
        # The other two decisions need no writer.
        await runs.decide(letter.run_id, Decision(action="edit", text="Mein Text"))
        exported = await runs.decide(letter.run_id, APPROVE)
    assert exported.status == "exported"


@pytest.mark.parametrize(
    ("text", "comment", "problem"),
    [
        pytest.param(
            "Ich heiße Mara Beispiel, 10115 Berlin.",
            "Bitte kürzer.",
            "the letter holds your contact details (city, name)",
            id="in-the-letter",
        ),
        pytest.param(
            "Mein Text",
            "Schreib auch meine Adresse: Musterweg 1.",
            "your comment holds your contact details (street)",
            id="in-the-comment",
        ),
        pytest.param(
            "Meine Nummer: 030 23125001",
            "Bitte kürzer.",
            "the letter holds your contact details (phone)",
            id="as-the-run-saved-it",
        ),
        pytest.param(
            "Meine Nummer: 030 23125999",
            "Bitte kürzer.",
            "the letter holds your contact details (phone)",
            id="as-it-is-now",
        ),
    ],
)
async def test_contact_details_are_never_sent_back(
    text: str, comment: str, problem: str, db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
        edit = Decision(action="edit", text=text)
        letter = await runs.decide(letter.run_id, edit)

    writer = RecordingWriter()
    send_back = Decision(action="send_back", text=comment)
    async with _open_runs(db, letters, writer, _my_new_files) as runs:
        with pytest.raises(ContactDetailsError) as caught:
            await runs.decide(letter.run_id, send_back)
        assert await runs.get(letter.run_id) == letter
    assert str(caught.value) == (
        f"{problem}, and they must not go to a model. Take them out first"
    )
    assert writer.requests == []


async def test_an_old_city_without_its_postal_code_stops_no_send_back(
    db: Path, letters: Path
) -> None:
    old = SAMPLE.me.contact.model_copy(update={"city": "Berlin"})
    me = SAMPLE.me.model_copy(update={"contact": old})
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE.model_copy(update={"me": me}))
        edit = Decision(action="edit", text="Ich habe in Berlin gearbeitet.")
        letter = await runs.decide(letter.run_id, edit)

    writer = RecordingWriter()
    async with _open_runs(db, letters, writer, _my_new_files) as runs:
        await runs.decide(letter.run_id, SEND_BACK)
    assert writer.requests


async def test_a_retry_uses_the_files_that_the_failed_decision_loaded(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
    async with _open_runs(db, letters, FailingWriter(), _my_new_files) as runs:
        with pytest.raises(StepError) as caught:
            await runs.decide(letter.run_id, SEND_BACK)
        assert caught.value.letter.changed == ("profile", "me")

    rust = Paragraph(facts=("F1",), text="In einem eigenen Projekt lerne ich Rust.")
    writer = AnsweringWriter(Draft(paragraphs=(rust,), gaps=()))
    async with _open_runs(db, letters, writer) as runs:
        retried = await runs.retry(letter.run_id)
        assert retried.changed == ("profile", "me")
        # Nothing has changed since then, so the next decision says so.
        exported = await runs.decide(letter.run_id, APPROVE)
    [request] = writer.requests
    assert request.job == SAMPLE.job
    assert request.languages == (Language(language="Spanisch", level="A2"),)
    assert request.facts == {"F1": "Ich lerne Rust."}
    assert request.places == {"F1": Place(kind="own_project")}
    assert exported.changed == ()
    assert squeezed("030 23125999") in pdf_text(Path(exported.path))


@pytest.mark.parametrize("edit_first", [False, True])
async def test_an_export_uses_my_new_contact_details(
    edit_first: bool, db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
    async with _open_runs(db, letters, BrokenWriter(), _my_new_phone) as runs:
        if edit_first:
            edit = Decision(action="edit", text="Mein Text")
            letter = await runs.decide(letter.run_id, edit)
            assert letter.changed == ("me",)
        exported = await runs.decide(letter.run_id, APPROVE)
    _assert_exported(exported, letter, _my_new_phone(SAMPLE).me.contact)


def _with_facts(**facts: str) -> Refresh:
    """My files with these facts, new ones or in place of the old ones.

    All of them are from the employer of F1.
    """

    def refresh(inputs: Inputs) -> Inputs:
        me = inputs.me
        places = me.places | dict.fromkeys(facts, me.places["F1"])
        new = me.model_copy(update={"facts": me.facts | facts, "places": places})
        return inputs.model_copy(update={"me": new})

    return refresh


# DRAFT says "Seit 2022", and F1 doesn't say it any more.
CORRECTED = _with_facts(F1=SAMPLE.me.facts["F1"].replace("2022", "2023"))
NEW_PROBLEM = "paragraph 1: the number 2022 is not in any fact of Muster Web"


async def test_an_approval_after_i_have_corrected_a_fact_first_shows_the_problem(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, AnsweringWriter(DRAFT)) as runs:
        letter = await runs.start(SAMPLE)
    # The broken writer shows that no model corrects a letter that I have approved.
    async with _open_runs(db, letters, BrokenWriter(), CORRECTED) as runs:
        with pytest.raises(NotReviewedError) as caught:
            await runs.decide(letter.run_id, APPROVE, etag=letter.etag)
        assert str(caught.value) == (
            "version 1 was not exported, because your facts have changed, and the "
            "check found a new problem. Read it, then approve it again"
        )
        stopped = caught.value.letter
        assert stopped == await runs.get(letter.run_id)
        assert stopped == replace(
            letter,
            problems=(NEW_PROBLEM,),
            claims=stopped.claims,
            changed=("me",),
        )
        assert (stopped.etag, not letters.exists()) == (letter.etag, True)

        exported = await runs.decide(letter.run_id, APPROVE, etag=letter.etag)
    _assert_exported(exported, letter)
    assert exported.changed == ()  # the first approval has said it


@pytest.mark.parametrize(
    ("draft", "problems"), [(DRAFT, ()), (FALSE_DRAFT, (PROBLEM,))]
)
async def test_an_added_fact_and_a_problem_that_i_know_stop_no_approval(
    draft: Draft, problems: tuple[str, ...], db: Path, letters: Path
) -> None:
    writer = AnsweringWriter(draft, draft)  # the correction has the same problem
    async with _open_runs(db, letters, writer) as runs:
        letter = await runs.start(SAMPLE)
        assert letter.problems == problems
    refresh = _with_facts(F6="Ich habe Rust benutzt.")
    async with _open_runs(db, letters, BrokenWriter(), refresh) as runs:
        exported = await runs.decide(letter.run_id, APPROVE)
    _assert_exported(exported, letter)
    assert exported.changed == ("me",)


async def test_an_approval_after_a_failed_export_checks_my_new_facts_too(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, AnsweringWriter(DRAFT)) as runs:
        letter = await runs.start(SAMPLE)
        letters.write_text("a file where the folder should be")
        with pytest.raises(StepError):
            await runs.decide(letter.run_id, APPROVE)
    letters.unlink()
    async with _open_runs(db, letters, BrokenWriter(), CORRECTED) as runs:
        with pytest.raises(NotReviewedError) as caught:
            await runs.decide(letter.run_id, APPROVE)
        assert caught.value.letter.status == "waiting"
        assert caught.value.letter.problems == (NEW_PROBLEM,)
        exported = await runs.decide(letter.run_id, APPROVE)
    _assert_exported(exported, letter)


async def test_a_new_problem_is_saved_also_if_the_way_back_to_the_review_stops(
    db: Path, letters: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run has my new facts by then, so the next approval wouldn't find it."""

    def broken(state: LetterState) -> LetterState:
        raise RuntimeError("the check broke")

    async with _open_runs(db, letters, AnsweringWriter(DRAFT)) as runs:
        letter = await runs.start(SAMPLE)
    async with _open_runs(db, letters, BrokenWriter(), CORRECTED) as runs:
        # Only the step fails. The approval itself has its own import.
        monkeypatch.setattr("cover_letter_agent.workflow.steps.check_letter", broken)
        with pytest.raises(RuntimeError):
            await runs.decide(letter.run_id, APPROVE)
        failed = await runs.get(letter.run_id)
    assert (failed.failed_step, failed.problems) == ("check", (NEW_PROBLEM,))
    assert failed.changed == ("me",)


async def test_the_pictures_show_the_same_letter_that_an_approval_exports(
    db: Path, letters: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exported: list[WholeLetter] = []

    def export(letter: WholeLetter, signature: Path | None) -> bytes:
        exported.append(letter)
        return b"%PDF"

    monkeypatch.setattr("cover_letter_agent.workflow.steps.letter_pdf", export)
    async with _open_runs(db, letters, FakeWriter(), _my_new_phone) as runs:
        letter = await runs.start(SAMPLE)
        pictures = await runs.pages(letter, fresh=True)
        assert pictures != await runs.pages(letter, fresh=False)  # my old phone number
        await runs.decide(letter.run_id, APPROVE)
    [whole] = exported
    assert pictures == letter_pictures(whole, signed=False)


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
    """My own text has no facts here. The gaps stay."""
    my_text = "Zeile\n" * 60
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
        edited = await runs.decide(letter.run_id, Decision(action="edit", text=my_text))
    assert edited == Letter(
        run_id=letter.run_id,
        job=SAMPLE.job,
        status="waiting",
        version=2,
        text=my_text,
        problems=("the letter needs 2 pages",),
        path="",
        recipient=letter.recipient,
        subject=letter.subject,
        paragraphs=(Paragraph(facts=("T1",), text=my_text.strip()),),
        gaps=letter.gaps,
        decided=2,  # not 1: I wrote version 2 myself, so I know it
        typed=(("T1", " ".join(my_text.split())),),
    )


async def test_after_an_edit_each_paragraph_keeps_its_facts(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, AnsweringWriter(DRAFT)) as runs:
        letter = await runs.start(SAMPLE)
        text = letter.text.replace("baue ich", "baue ich gern")
        edited = await runs.decide(letter.run_id, Decision(action="edit", text=text))
    facts = [paragraph.facts for paragraph in edited.paragraphs]
    assert facts == [("F1", "F2"), ("F4",), (), ()]
    assert (edited.gaps, edited.problems) == (DRAFT.gaps, ())


async def test_an_old_letter_that_i_bring_back_has_its_facts_again(
    db: Path, letters: Path
) -> None:
    """The first one has no name and no number to search for."""
    first = Paragraph(facts=("F2",), text="Mir ist wichtig, dass ein Programm hilft.")
    old = Draft(paragraphs=(first,), gaps=())
    async with _open_runs(db, letters, AnsweringWriter(old, DRAFT)) as runs:
        letter = await runs.start(SAMPLE)
        await runs.decide(letter.run_id, SEND_BACK)
        edit = Decision(action="edit", text=letter.text)
        back = await runs.decide(letter.run_id, edit)
    assert back.paragraphs == letter.paragraphs


async def test_an_edit_of_the_heading_keeps_the_text_and_its_facts(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, RecordingWriter()) as runs:
        letter = await runs.start(SAMPLE)
        # My file has the whole letter, but I have changed only the subject.
        edit = Decision(action="edit", text=letter.text, subject=("Neu", "Zeile 2"))
        edited = await runs.decide(letter.run_id, edit)
        assert edited == replace(
            letter, version=2, decided=2, subject=("Neu", "Zeile 2")
        )
        # And here it has nothing but the company.
        edit = Decision(action="edit", recipient=())
        edited = await runs.decide(letter.run_id, edit)
        assert edited == replace(
            letter, version=3, decided=2, subject=("Neu", "Zeile 2"), recipient=()
        )


async def test_the_writer_never_corrects_a_letter_that_i_have_just_edited(
    db: Path, letters: Path
) -> None:
    """After an edit of the heading, the text still has the facts of each paragraph.

    My facts have changed since the draft, so the check finds a problem in them.
    """
    async with _open_runs(db, letters, RecordingWriter()) as runs:
        letter = await runs.start(SAMPLE)
        assert letter.problems == ()
    writer = RecordingWriter()
    async with _open_runs(db, letters, writer, _my_new_files) as runs:
        edit = Decision(action="edit", text=letter.text, subject=("Neu",))
        edited = await runs.decide(letter.run_id, edit)
    assert edited.problems != ()  # or this test would prove nothing
    assert writer.requests == []
    assert (edited.text, edited.subject) == (letter.text, ("Neu",))


async def test_a_send_back_keeps_my_heading(db: Path, letters: Path) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
        edit = Decision(action="edit", recipient=("Muster AG",), subject=("Neu",))
        await runs.decide(letter.run_id, edit)
        sent_back = await runs.decide(letter.run_id, SEND_BACK)
    assert "Bitte kürzer." in sent_back.text
    assert (sent_back.recipient, sent_back.subject) == (("Muster AG",), ("Neu",))


async def test_an_edit_of_the_heading_is_no_review_of_the_text(
    db: Path, letters: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """I press Ctrl+C before I see letter 2, and then I only change its subject.

    The run stops again before it shows me the result. So I still haven't seen the
    text, and an approval must not export it.
    """
    writer = SlowWriter(DRAFT, FALSE_DRAFT)
    async with _open_runs(db, letters, writer) as runs:
        first = await runs.start(SAMPLE)
        await _stop(runs.decide(first.run_id, SEND_BACK), writer)

    checks = iter([True, False])  # the one after the edit breaks

    def breaks_later(letter: WholeLetter) -> list[str]:
        if next(checks):
            return []
        raise RuntimeError("the check broke")

    async with _open_runs(db, letters, BrokenWriter()) as runs:
        with monkeypatch.context() as patch:
            patch.setattr(
                "cover_letter_agent.workflow.steps.find_problems", breaks_later
            )
            with pytest.raises(RuntimeError, match="the check broke"):
                edit = Decision(action="edit", subject=("Neu",))
                await runs.decide(first.run_id, edit)
        with pytest.raises(NotReviewedError, match="^version 3 was not exp") as caught:
            await runs.decide(first.run_id, APPROVE)
        assert caught.value.letter.subject == ("Neu",)
        assert not letters.exists()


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
        failed = replace(letter, status="failed", decided=1, failed_step="draft")
        assert caught.value.letter == failed

    writer = RecordingWriter()
    async with _open_runs(db, letters, writer) as runs:
        retried = await runs.retry(letter.run_id)
    assert (retried.status, retried.version) == ("waiting", 2)
    [request] = writer.requests
    assert request.comment == "Bitte kürzer."
    assert request.previous == only_paragraphs(letter.text)
    assert not letters.exists()


async def test_a_failed_export_needs_no_new_draft_and_no_new_approval(
    db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
        letters.write_text("a file where the folder should be")
        with pytest.raises(StepError, match="Not a directory") as caught:
            await runs.decide(letter.run_id, APPROVE)
        failed = replace(letter, status="failed", decided=1, failed_step="export")
        assert caught.value.letter == failed

    letters.unlink()
    # The broken writer shows that the retry asks for no draft.
    async with _open_runs(db, letters, BrokenWriter()) as runs:
        exported = await runs.retry(letter.run_id)
    assert exported.status == "exported"
    _assert_exported(exported, letter)


async def test_my_signature_is_in_the_pdf_but_never_in_the_saved_run(
    db: Path, letters: Path, tmp_path: Path
) -> None:
    signature = tmp_path / "signature.png"
    signature.write_bytes(PNG)
    async with _open_runs(db, letters, FakeWriter(), signature=signature) as runs:
        letter = await runs.start(SAMPLE)
        exported = await runs.decide(letter.run_id, APPROVE)
    assert count_pictures(Path(exported.path)) == 1
    saved = db.read_bytes()
    assert PNG not in saved
    assert b"signature.png" not in saved


async def test_a_retry_takes_a_corrected_signature(
    db: Path, letters: Path, tmp_path: Path
) -> None:
    signature = tmp_path / "signature.png"
    signature.write_bytes(b"no picture")
    # The broken writer shows that no step but the export runs again.
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
    async with _open_runs(db, letters, BrokenWriter(), signature=signature) as runs:
        with pytest.raises(StepError, match=f"^{signature}: can't be read as a PNG"):
            await runs.decide(letter.run_id, APPROVE)
        assert not letters.exists()

        signature.write_bytes(PNG)
        exported = await runs.retry(letter.run_id)
    assert exported.status == "exported"
    assert count_pictures(Path(exported.path)) == 1


async def test_an_error_of_the_export_does_not_hold_my_name(
    db: Path, letters: Path
) -> None:
    """The path of the PDF does, and so does the text of an OSError."""
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
        folder = letters / letter.run_id
        (folder / "Anschreiben_Mara_Beispiel.pdf").mkdir(parents=True)
        with pytest.raises(StepError) as caught:
            await runs.decide(letter.run_id, APPROVE)
    assert str(caught.value) == f"{folder}: Is a directory"


@pytest.fixture(params=["failed", "stopped", "only_saved"])
async def sent_back(request: pytest.FixtureRequest, db: Path, letters: Path) -> Letter:
    """The first letter of a run whose second draft isn't written."""
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
        if request.param == "only_saved":
            await runs.decide(letter.run_id, SEND_BACK, write=False)
    if request.param == "failed":
        async with _open_runs(db, letters, FailingWriter()) as runs:
            with pytest.raises(StepError):
                await runs.decide(letter.run_id, SEND_BACK)
    if request.param == "stopped":
        writer = SlowWriter()
        async with _open_runs(db, letters, writer) as runs:
            await _stop(runs.decide(letter.run_id, SEND_BACK), writer)
    async with _open_runs(db, letters, BrokenWriter()) as runs:
        sent_back = await runs.get(letter.run_id)
    status = "failed" if request.param == "failed" else "unfinished"
    assert (sent_back.status, sent_back.text) == (status, letter.text)
    return letter


async def test_after_a_failed_or_stopped_send_back_the_last_letter_can_be_approved(
    sent_back: Letter, db: Path, letters: Path
) -> None:
    # The broken writer shows that this asks for no draft.
    async with _open_runs(db, letters, BrokenWriter(), _my_new_phone) as runs:
        exported = await runs.decide(sent_back.run_id, APPROVE)
    assert (exported.status, exported.version) == ("exported", 1)
    _assert_exported(exported, sent_back, _my_new_phone(SAMPLE).me.contact)


async def test_an_approval_after_a_failed_send_back_first_shows_a_new_problem(
    db: Path, letters: Path
) -> None:
    """The letter was fine until the send back loaded my new facts.

    No writer corrects it: I have approved this letter, so the next approval exports
    it as it is.
    """
    async with _open_runs(db, letters, FakeWriter()) as runs:
        letter = await runs.start(SAMPLE)
        assert letter.problems == ()
    async with _open_runs(db, letters, FailingWriter(), _my_new_files) as runs:
        with pytest.raises(StepError):
            await runs.decide(letter.run_id, SEND_BACK)

    writer = RecordingWriter()
    async with _open_runs(db, letters, writer) as runs:
        with pytest.raises(NotReviewedError, match="your facts have changed") as caught:
            await runs.decide(letter.run_id, APPROVE)
        stopped = caught.value.letter
        assert (stopped.status, stopped.text) == ("waiting", letter.text)
        assert stopped.problems != ()
        assert stopped.changed == ("profile", "me")  # the send back has loaded them
        assert not letters.exists()

        exported = await runs.decide(letter.run_id, APPROVE)
    assert writer.requests == []
    _assert_exported(exported, letter, _my_new_files(SAMPLE).me.contact)


async def test_an_approval_after_a_failed_check_of_my_edit_first_shows_its_problems(
    db: Path, letters: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """My facts are the same, so the message must not blame them."""

    def broken(letter: WholeLetter) -> list[str]:
        raise RuntimeError("the check broke")

    async with _open_runs(db, letters, AnsweringWriter(DRAFT)) as runs:
        letter = await runs.start(SAMPLE)
        text = letter.text.replace("2022", "2018")
        with monkeypatch.context() as patch:
            patch.setattr("cover_letter_agent.workflow.steps.find_problems", broken)
            with pytest.raises(RuntimeError):
                await runs.decide(letter.run_id, Decision(action="edit", text=text))
        with pytest.raises(NotReviewedError, match="haven't reviewed all") as caught:
            await runs.decide(letter.run_id, APPROVE)
        assert len(caught.value.letter.problems) == 1
        exported = await runs.decide(letter.run_id, APPROVE)
    assert exported.status == "exported"


async def test_after_a_failed_or_stopped_send_back_the_last_letter_can_be_edited(
    sent_back: Letter, db: Path, letters: Path
) -> None:
    async with _open_runs(db, letters, BrokenWriter()) as runs:
        edit = Decision(action="edit", text="Mein Text")
        edited = await runs.decide(sent_back.run_id, edit)
    assert edited == replace(
        sent_back,
        version=2,
        text="Mein Text",
        decided=2,
        **_typed("Mein Text"),
    )


async def test_a_letter_can_be_sent_back_again_after_a_failed_or_stopped_send_back(
    sent_back: Letter, db: Path, letters: Path
) -> None:
    again = Decision(action="send_back", text="Bitte länger.")
    async with _open_runs(db, letters, FailingWriter()) as runs:
        with pytest.raises(StepError) as caught:
            await runs.decide(sent_back.run_id, again)
        assert caught.value.letter.text == sent_back.text

    writer = RecordingWriter()
    async with _open_runs(db, letters, writer) as runs:
        await runs.decide(sent_back.run_id, again, write=False)
        assert writer.requests == []
        letter = await runs.retry(sent_back.run_id)
    assert (letter.status, letter.version) == ("waiting", 2)
    assert [request.comment for request in writer.requests] == ["Bitte länger."]


async def test_if_a_file_cannot_be_used_a_failed_or_stopped_run_stays_as_it_is(
    sent_back: Letter, db: Path, letters: Path
) -> None:
    def broken(inputs: Inputs) -> Inputs:
        raise MeError("me.toml: contact.phone: is empty")

    async with _open_runs(db, letters, FakeWriter(), broken) as runs:
        before = await runs.get(sent_back.run_id)
        with pytest.raises(MeError):
            await runs.decide(sent_back.run_id, APPROVE)
        assert await runs.get(sent_back.run_id) == before


async def test_a_letter_whose_check_failed_is_checked_before_a_decision(
    db: Path, letters: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(letter: WholeLetter) -> list[str]:
        raise RuntimeError("the check broke")

    long_text = Decision(action="edit", text="Zeile\n" * 60)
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
    assert exported.problems == ("the letter needs 2 pages",)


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
        await _stop(runs.start(SAMPLE), writer)

    async with _open_runs(db, letters, FakeWriter()) as runs:
        [stopped] = await runs.pending()
        assert stopped.status == "unfinished"
        with pytest.raises(NoDecisionError, match="no letter yet, retry or discard it"):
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
    """In older code, the first save of a run held no values."""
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
        # At once, and not only when the file is closed: the server keeps it open.
        assert b"030 23125999" not in _saved_bytes(db)
        assert letter.run_id.encode() not in _saved_bytes(db)
        with pytest.raises(UnknownRunError):
            await runs.get(letter.run_id)
        assert await runs.pending() == [kept]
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


async def test_the_last_changed_run_comes_first(db: Path, letters: Path) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        first = await runs.start(SAMPLE)
        second = await runs.start(SAMPLE)
        third = await runs.start(SAMPLE)
        third = await runs.decide(third.run_id, APPROVE)
        first = await runs.decide(first.run_id, SEND_BACK)
        assert await runs.all() == [first, third, second]
        assert await runs.pending() == [first, second]


async def test_a_run_that_another_window_deletes_meanwhile_is_not_in_the_list(
    db: Path, letters: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The list reads the IDs first and then each run."""
    read_ids = LetterRuns._run_ids
    async with _open_runs(db, letters, FakeWriter()) as runs:
        kept, deleted = await runs.start(SAMPLE), await runs.start(SAMPLE)

        async def run_ids(self: LetterRuns) -> list[str]:
            ids = await read_ids(self)
            await self.discard(deleted.run_id)
            return ids

        monkeypatch.setattr(LetterRuns, "_run_ids", run_ids)
        assert await runs.all() == [kept]


async def test_a_new_file_has_an_empty_list(db: Path, letters: Path) -> None:
    async with _open_runs(db, letters, FakeWriter()) as runs:
        assert await runs.all() == []


async def test_tracing_is_off_in_every_step(db: Path, letters: Path) -> None:
    writer = TracingWriter()
    with tracing_context(enabled=True):
        assert tracing_is_enabled()  # or this test would prove nothing
        async with _open_runs(db, letters, writer) as runs:
            letter = await runs.start(SAMPLE)
            await runs.decide(letter.run_id, SEND_BACK)
    assert writer.tracing == [False] * 4


async def test_tracing_is_off_while_a_run_is_only_saved(
    db: Path, letters: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No step runs here, but LangGraph would send the inputs to LangSmith."""
    tracing: list[object] = []
    save = AsyncSqliteSaver.aput

    async def aput(
        self: AsyncSqliteSaver,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        tracing.append(tracing_is_enabled())
        return await save(self, config, checkpoint, metadata, new_versions)

    monkeypatch.setattr(AsyncSqliteSaver, "aput", aput)
    with tracing_context(enabled=True):
        async with _open_runs(db, letters, FakeWriter()) as runs:
            await runs.create(SAMPLE)
    assert tracing == [False]
