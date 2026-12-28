"""The letters as the web app sees them: the saved runs together with the queue."""

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Literal, cast

from job_match_agent.pipeline import ba_link
from pydantic import BaseModel

from cover_letter_agent.api.errors import (
    BeingWrittenError,
    NoFileError,
    NoPageError,
    why_it_failed,
)
from cover_letter_agent.api.queue import LetterQueue, Queued, Writing
from cover_letter_agent.export.pdf import ExportError, pdf_picture
from cover_letter_agent.heading import short_title
from cover_letter_agent.inputs.load import Inputs
from cover_letter_agent.inputs.me import Contact
from cover_letter_agent.letter import split_letter
from cover_letter_agent.workflow.runs import (
    Letter,
    LetterRuns,
    NamedFact,
    NothingToRetryError,
    Status,
    StepError,
)
from cover_letter_agent.workflow.state import Decision

# No "review": if that step raises an error, the run still waits for you.
type FailedStep = Literal["draft", "check", "fix", "export"]


class Failed(BaseModel):
    """A step has failed. A retry can help."""

    kind: Literal["failed"] = "failed"
    failed_step: FailedStep
    reason: str | None  # None after a bug, and after a restart of the server


class Idle(BaseModel):
    """Nothing happens until you do something.

    ``stopped``: the server ended before the letter was ready. A retry goes on with it.
    """

    kind: Literal["review", "exported", "stopped"]


# TypeScript sees from ``kind`` which one it is (a discriminated union).
type State = Queued | Writing | Failed | Idle

_IDLE: dict[Status, Idle] = {
    "waiting": Idle(kind="review"),
    "exported": Idle(kind="exported"),
    # A letter that is being written has this status too. But the queue knows about
    # that one, unless you write it in the terminal.
    "unfinished": Idle(kind="stopped"),
}


class LetterJob(BaseModel):
    """The job that a letter is for."""

    ref: str
    title: str
    short_title: str  # without "(m/w/d)"
    employer: str
    link: str  # the ad on arbeitsagentur.de, where you apply


class LetterSummary(BaseModel):
    """A letter in the list."""

    run_id: str
    job: LetterJob | None  # None: older code was killed before the first step
    version: int  # 0 as long as there is no letter yet
    state: State
    changed_at: datetime  # for an exported letter: when you approved it


class Mark(BaseModel):
    """Something that is wrong in one paragraph, to underline."""

    words: str  # as they stand in the paragraph. Empty: it is about all of it
    reason: str
    typed: bool  # it is about your own words


class LetterParagraph(BaseModel):
    """A part of the letter, as you can edit it. Also the salutation and greeting."""

    text: str
    facts: tuple[str, ...]  # their IDs
    problems: tuple[Mark, ...]


class Sender(BaseModel):
    """You, as at the top of the letter."""

    name: str
    address: str  # in one line


class LetterDetails(LetterSummary):
    """All that you need for a review."""

    etag: str  # of this letter. A decision has to name it
    changed: tuple[str, ...]  # "profile", "me": the last decision found them changed
    sender: Sender | None  # None only if job is None
    recipient: tuple[str, ...]  # the company and its address, line by line
    subject: tuple[str, ...]
    # The BA sends only the place of work, so you have to check if the company is there.
    has_address_from_ad: bool
    text: str  # the letter below the heading
    # The whole letter in its order. Joined with an empty line, they are the text
    # that an edit sends.
    paragraphs: tuple[LetterParagraph, ...]
    # All your facts, because a problem can name any of them, and the typed ones.
    facts: dict[str, NamedFact]
    gaps: tuple[str, ...]  # what the ad asks for and no fact shows
    problems: tuple[str, ...]  # those of the whole letter, for example two pages
    left_out: tuple[str, ...]  # your sentences that the writer has left out
    # How many pictures of the finished letter there are. 0 as long as there is no
    # letter.
    pages: int


class Desk:
    """All requests about letters come here, and it takes one after the other.

    So two clicks at the same time give one letter. And no request sees a letter that is
    saved but not in the queue yet. It would look as if it had been stopped.

    Only the queue doesn't wait for this lock, because it writes for minutes. So always
    ask the queue first and read the run after that. The other way round, a letter that
    gets ready in between would look as if it had been stopped.
    """

    def __init__(self, runs: LetterRuns, queue: LetterQueue) -> None:
        self._runs = runs
        self._queue = queue
        self._lock = asyncio.Lock()

    async def all(self) -> list[LetterSummary]:
        """Also the exported letters. The last changed one comes first."""
        async with self._lock:
            states = self._queue.states()
            return [
                LetterSummary(
                    run_id=letter.run_id,
                    job=_job(letter),
                    version=letter.version,
                    state=self._state(letter, states.get(letter.run_id)),
                    changed_at=_changed_at(letter),
                )
                for letter in await self._runs.all()
            ]

    async def get(self, run_id: str) -> LetterDetails:
        """Raises ``UnknownRunError``."""
        async with self._lock:
            return await self._get(run_id)

    async def find(self, ref: str) -> LetterDetails | None:
        """The letter for this job that isn't exported yet, if there is one."""
        async with self._lock:
            return await self._find(ref)

    async def start(self, inputs: Inputs) -> LetterDetails:
        """Saves a new letter. The queue writes it in the background.

        Loading the inputs takes time, and another request can have started a letter for
        this job meanwhile. Then you get that one.
        """
        async with self._lock:
            letter = await self._find(inputs.job.ref)
            if letter is not None:
                return letter
            run_id = (await self._runs.create(inputs)).run_id
            self._queue.add(run_id)
            return await self._get(run_id)

    async def decide(self, run_id: str, decision: Decision, etag: str) -> LetterDetails:
        """``etag`` is of the letter that you have seen. A send back is queued.

        Raises ``BeingWrittenError`` and what ``LetterRuns.decide`` raises, but never
        ``StepError``. That one means that your approval is saved and only the export
        has failed. So you get the letter with the state ``failed``.
        """
        async with self._lock:
            self._refuse_if_in_queue(run_id)
            try:
                await self._runs.decide(run_id, decision, etag=etag, write=False)
            except StepError as exc:
                self._queue.reasons[run_id] = why_it_failed(exc)
            if decision.action == "send_back":
                self._queue.add(run_id)
            return await self._get(run_id)

    async def retry(self, run_id: str) -> LetterDetails:
        """The queue goes on with a failed or stopped letter.

        Raises ``UnknownRunError``, ``BeingWrittenError`` or ``NothingToRetryError``.
        """
        async with self._lock:
            self._refuse_if_in_queue(run_id)
            # The queue would notice it too, but too late to tell you.
            letter = await self._runs.get(run_id)
            if not letter.takes_retry:
                raise NothingToRetryError(letter)
            self._queue.add(run_id)
            return await self._get(run_id)

    async def delete(self, run_id: str) -> None:
        """Raises ``UnknownRunError``. An exported PDF stays."""
        async with self._lock:
            # First, because the next save of a running letter would bring it back.
            await self._queue.remove(run_id)
            await self._runs.discard(run_id)

    async def file(self, run_id: str) -> Path:
        """The PDF. Raises ``UnknownRunError`` or ``NoFileError``."""
        async with self._lock:
            return _existing((await self._runs.get(run_id)).path)

    async def page(self, run_id: str, number: int) -> bytes:
        """One page of the finished letter as a picture (SVG).

        Before the approval it is what an approval would export now, without your
        signature. After it, it is the page of the saved PDF.

        Raises ``UnknownRunError``, ``NoPageError`` or ``NoFileError`` if the PDF is
        gone. If an approval would fail because of one of your files, it raises
        ``ProfileError``, ``MeError`` or ``ExportError``.
        """
        async with self._lock:
            letter = await self._runs.get(run_id)
            if letter.path:
                picture = pdf_picture(_existing(letter.path), number)
                if picture is None:
                    raise NoPageError
                return picture
            pages = await self._runs.pages(letter, fresh=True)
            if not 1 <= number <= len(pages):
                raise NoPageError
            return pages[number - 1]

    def _refuse_if_in_queue(self, run_id: str) -> None:
        if run_id in self._queue.states():
            raise BeingWrittenError

    async def _find(self, ref: str) -> LetterDetails | None:
        for letter in await self._runs.pending():
            if letter.job is not None and letter.job.ref == ref:
                return await self._get(letter.run_id)
        return None

    async def _get(self, run_id: str) -> LetterDetails:
        in_queue = self._queue.states().get(run_id)
        letter = await self._runs.get(run_id)
        paragraphs, problems = _paragraphs(letter)
        return LetterDetails(
            run_id=letter.run_id,
            job=_job(letter),
            version=letter.version,
            state=self._state(letter, in_queue),
            changed_at=_changed_at(letter),
            etag=letter.etag,
            changed=letter.changed,
            sender=_sender(await self._runs.contact(letter)),
            recipient=letter.recipient,
            subject=letter.subject,
            has_address_from_ad=letter.has_address_from_ad,
            text=letter.text,
            paragraphs=paragraphs,
            facts=await self._runs.facts(letter),
            gaps=letter.gaps,
            problems=problems,
            left_out=letter.left_out,
            pages=await self._count_pages(letter),
        )

    async def _count_pages(self, letter: Letter) -> int:
        """Never fails, because you must be able to read the letter in any case."""
        try:
            return len(await self._runs.pages(letter, fresh=False))
        except ExportError:
            return 1  # so the web app asks for this picture, and gets the reason

    def _state(self, letter: Letter, in_queue: Queued | Writing | None) -> State:
        if in_queue is not None:
            return in_queue
        if letter.status == "failed":
            return Failed(
                failed_step=cast(FailedStep, letter.failed_step),
                reason=self._queue.reasons.get(letter.run_id),
            )
        return _IDLE[letter.status]


def _existing(pdf: str) -> Path:
    """Raises ``NoFileError``.

    Before the export the path is empty. Python takes that as the folder in which the
    server runs, so it is no file either.
    """
    path = Path(pdf)
    if not path.is_file():
        raise NoFileError
    return path


def _job(letter: Letter) -> LetterJob | None:
    job = letter.job
    if job is None:
        return None
    return LetterJob(
        ref=job.ref,
        title=job.title,
        short_title=short_title(job.title),
        employer=job.employer,
        link=ba_link(job.ref),
    )


def _changed_at(letter: Letter) -> datetime:
    # Only None in a Letter that no run has saved.
    return cast(datetime, letter.changed_at)


def _sender(contact: Contact | None) -> Sender | None:
    if contact is None:
        return None
    return Sender(name=contact.name, address=f"{contact.street}, {contact.city}")


def _paragraphs(
    letter: Letter,
) -> tuple[tuple[LetterParagraph, ...], tuple[str, ...]]:
    """The text in its parts, and the problems that belong to none of them.

    The parts come from the text and not from the run: after a failed check, the run
    can still hold those of an older text.
    """
    salutation, texts = split_letter(letter.text)
    # A claim counts its paragraph, so it fits only the text that was checked.
    checked = [part.text for part in letter.paragraphs] == texts
    claims = letter.claims if checked else ()
    # casefold: a run of older code can have "Seit" where the letter has "seit".
    facts = {part.text.casefold(): part.facts for part in letter.paragraphs}
    paragraphs = [
        LetterParagraph(
            text=text,
            facts=facts.get(text.casefold(), ()),
            problems=tuple(
                Mark(words=claim.words, reason=claim.reason, typed=claim.typed)
                for claim in claims
                if claim.paragraph == number
            ),
        )
        for number, text in enumerate(texts, start=1)
    ]
    if salutation:
        paragraphs.insert(0, LetterParagraph(text=salutation, facts=(), problems=()))
    shown = {str(claim) for claim in claims}
    problems = tuple(p for p in letter.problems if p not in shown)
    return tuple(paragraphs), problems
