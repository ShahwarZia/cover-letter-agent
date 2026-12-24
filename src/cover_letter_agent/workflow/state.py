"""What a run saves (``LetterState``) and the answer to a review (``Decision``)."""

from typing import Literal, Self, TypedDict

from pydantic import BaseModel, ConfigDict, model_validator

from cover_letter_agent.inputs.load import Inputs


class LetterState(TypedDict, total=False):
    """Plain values only, because LangGraph saves them after every step.

    ``total=False`` lets a step return only the fields it changes.
    """

    run_id: str
    inputs: dict[str, object]  # the run's own copy, replaced at each decision
    changed: list[str]  # the inputs that the last decision found changed
    version: int  # counts the texts: each draft and each edit adds 1
    text: str
    comment: str  # from the last send back
    problems: list[str]
    action: str  # of the last decision
    path: str  # of the exported file


def new_state(run_id: str, inputs: Inputs | None = None) -> LetterState:
    """Sets every field, so that a step can read each one without checking.

    Only a run that was killed before its first step has no ``inputs``.
    """
    return {
        "run_id": run_id,
        "inputs": {} if inputs is None else inputs.model_dump(mode="json"),
        "changed": [],
        "version": 0,
        "text": "",
        "comment": "",
        "problems": [],
        "action": "",
        "path": "",
    }


class Decision(BaseModel):
    """The answer to a review. ``text`` is the new letter or the comment."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    action: Literal["approve", "edit", "send_back"]
    text: str = ""

    @model_validator(mode="after")
    def _check_text(self) -> Self:
        has_text = bool(self.text.strip())
        if self.action == "approve" and has_text:
            raise ValueError("approve takes no text")
        if self.action != "approve" and not has_text:
            raise ValueError(f"{self.action} needs a text")
        return self


class Answer(Decision):
    """A decision, and the inputs that the run goes on with.

    Both in one value, so that LangGraph saves both or none. The inputs could
    also go in as ``Command(update=...)``. But if the process dies right after
    that is saved, the next decision adds a second update, and then LangGraph
    can't read the run any more.
    """

    inputs: Inputs
