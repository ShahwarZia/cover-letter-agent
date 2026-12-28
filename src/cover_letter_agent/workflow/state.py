"""What a run saves (``LetterState``) and the answer to a review (``Decision``)."""

from typing import Literal, Self, TypedDict

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from cover_letter_agent.heading import heading_lines, new_recipient, new_subject
from cover_letter_agent.inputs.job import Job
from cover_letter_agent.inputs.load import Inputs


class LetterState(TypedDict, total=False):
    """Plain values only, because LangGraph saves them after every step.

    ``total=False`` lets a step return only the fields it changes.

    A run saved by older code has no ``written``, ``known``, ``typed``, ``asked``,
    ``left_out``, ``paragraphs``, ``gaps``, ``fixes`` and ``decided``. So a step has to
    read these nine with ``state.get()``. It has no ``recipient`` and ``subject``
    either, but the step ``check`` adds them.
    """

    run_id: str
    inputs: dict[str, object]  # the run's own copy, replaced at each decision
    changed: list[str]  # the inputs that the last decision found changed
    version: int  # counts the letters: each draft, correction and edit adds 1
    decided: int  # the version of your last decision, 0 before the first one
    fixes: int  # how often the writer has tried to correct the last draft
    # The heading. It comes from the job ad, and after that only an edit changes it.
    recipient: list[str]  # the company and its address, can be empty
    subject: list[str]
    text: str  # the letter below the heading
    written: list[dict[str, object]]  # the writer's last paragraphs, with their facts
    known: list[dict[str, object]]  # the same from the letters before a send back
    # Your sentences that no fact shows, by ID: T1, T2, ... Also those that are gone,
    # so an undo brings everything back.
    typed: dict[str, str]
    asked: list[str]  # the typed facts that the writer got at the last send back
    left_out: list[str]  # those of them that its letter doesn't have
    paragraphs: list[dict[str, object]]  # those of the text as it is now
    gaps: list[str]  # what the ad asks for and no fact shows
    comment: str  # from the last send back
    problems: list[str]
    # Those of the problems that are about a paragraph, with the words that are wrong.
    claims: list[dict[str, object]]
    action: str  # of the last decision
    path: str  # of the exported file


def new_state(run_id: str, inputs: Inputs | None = None) -> LetterState:
    """Sets every field, so that a step can read each one without checking.

    A run lacks its ``inputs`` only if older code was killed before the first step.
    """
    state: LetterState = {
        "run_id": run_id,
        "inputs": {} if inputs is None else inputs.model_dump(mode="json"),
        "changed": [],
        "version": 0,
        "decided": 0,
        "fixes": 0,
        "recipient": [],
        "subject": [],
        "text": "",
        "written": [],
        "known": [],
        "typed": {},
        "asked": [],
        "left_out": [],
        "paragraphs": [],
        "gaps": [],
        "comment": "",
        "problems": [],
        "claims": [],
        "action": "",
        "path": "",
    }
    return state if inputs is None else state | new_heading(inputs.job)


def new_heading(job: Job) -> LetterState:
    return {"recipient": new_recipient(job), "subject": new_subject(job)}


class Decision(BaseModel):
    """The answer to a review. ``text`` is the new letter or the comment.

    An edit can change the text, the company and the subject. A part that is empty
    (the text) or None (the other two) stays as it is.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    action: Literal["approve", "edit", "send_back"]
    text: str = ""
    recipient: tuple[str, ...] | None = None
    subject: tuple[str, ...] | None = None

    @field_validator("recipient", "subject")
    @classmethod
    def _drop_empty_lines(cls, lines: tuple[str, ...] | None) -> tuple[str, ...] | None:
        """In the terminal, all below an empty line would count as the text."""
        return None if lines is None else heading_lines("\n".join(lines))

    @model_validator(mode="after")
    def _check_parts(self) -> Self:
        has_text = bool(self.text.strip())
        has_heading = self.recipient is not None or self.subject is not None
        if self.action == "approve" and has_text:
            raise ValueError("approve takes no text")
        if self.action == "send_back" and not has_text:
            raise ValueError("send_back needs a text")
        if self.action != "edit" and has_heading:
            raise ValueError(f"{self.action} takes no heading")
        if self.action == "edit" and not (has_text or has_heading):
            raise ValueError("edit needs a text or a heading")
        if self.subject == ():
            raise ValueError("the subject is empty")
        return self


class Answer(Decision):
    """A decision, and the inputs that the run goes on with.

    Both in one value, so that LangGraph saves both or none. The inputs could
    also go in as ``Command(update=...)``. But if the process dies right after
    that is saved, the next decision adds a second update, and then LangGraph
    can't read the run any more.
    """

    inputs: Inputs
