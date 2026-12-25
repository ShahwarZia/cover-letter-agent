from pathlib import Path

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import ValidationError

from cover_letter_agent.export import with_contact
from cover_letter_agent.inputs.load import load_sample
from cover_letter_agent.workflow.graph import LetterGraph, build_graph
from cover_letter_agent.workflow.state import (
    Answer,
    Decision,
    LetterState,
    new_state,
)
from cover_letter_agent.workflow.steps import LetterSteps, after_check
from cover_letter_agent.writer.fake import FakeWriter

pytestmark = pytest.mark.anyio

CONFIG: RunnableConfig = {"configurable": {"thread_id": "run-1"}}
SAMPLE = load_sample()
CONTACT = SAMPLE.me.contact


@pytest.fixture
def exported(tmp_path: Path) -> Path:
    """Where the letter of run-1 goes. Its folder doesn't exist yet."""
    return tmp_path / "letters" / "run-1.txt"


@pytest.fixture
def graph(exported: Path) -> LetterGraph:
    steps = LetterSteps(lambda job: FakeWriter(), exported.parent, print)
    return build_graph(steps, InMemorySaver())


async def _start(graph: LetterGraph) -> str:
    """The draft that waits for a decision."""
    await graph.ainvoke(new_state("run-1", SAMPLE), CONFIG, version="v2")
    [draft] = await _in_review(graph)
    return draft


async def _decide(graph: LetterGraph, decision: Decision) -> LetterState:
    answer = Answer(**decision.model_dump(), inputs=SAMPLE)
    result = await graph.ainvoke(
        Command(resume=answer.model_dump(mode="json")), CONFIG, version="v2"
    )
    return result.value


async def _in_review(graph: LetterGraph) -> list[str]:
    """The text that waits for a decision, or nothing."""
    snapshot = await graph.aget_state(CONFIG)
    return [pause.value for pause in snapshot.interrupts]


async def test_the_approved_text_is_exported(
    graph: LetterGraph, exported: Path
) -> None:
    draft = await _start(graph)
    assert not exported.parent.exists()

    state = await _decide(graph, Decision(action="approve"))

    assert await _in_review(graph) == []
    assert exported.read_text(encoding="utf-8") == with_contact(CONTACT, draft)
    assert state["path"] == str(exported)


async def test_an_edit_is_checked_and_reviewed_again(
    graph: LetterGraph, exported: Path
) -> None:
    my_text = "Schöne Grüße " * 201
    await _start(graph)

    state = await _decide(graph, Decision(action="edit", text=my_text))

    assert await _in_review(graph) == [my_text]
    assert state["version"] == 2
    assert state["problems"] == ["402 words, more than the limit of 400"]
    assert not exported.parent.exists()

    # A problem doesn't block the approval.
    await _decide(graph, Decision(action="approve"))
    assert exported.read_text(encoding="utf-8") == with_contact(CONTACT, my_text)


async def test_a_send_back_gives_a_new_draft_with_the_comment(
    graph: LetterGraph, exported: Path
) -> None:
    await _start(graph)

    state = await _decide(graph, Decision(action="send_back", text="Bitte kürzer."))

    [draft] = await _in_review(graph)
    assert "Bitte kürzer." in draft
    assert state["version"] == 2
    assert not exported.parent.exists()

    await _decide(graph, Decision(action="approve"))
    assert exported.read_text(encoding="utf-8") == with_contact(CONTACT, draft)


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param({"action": "publish"}, id="unknown-action"),
        pytest.param({"action": "edit"}, id="edit-without-text"),
        pytest.param({"action": "approve", "note": "ok"}, id="extra-field"),
    ],
)
async def test_an_invalid_answer_exports_nothing(
    graph: LetterGraph, exported: Path, answer: dict[str, str]
) -> None:
    draft = await _start(graph)

    inputs = SAMPLE.model_dump(mode="json")
    with pytest.raises(ValidationError):
        await graph.ainvoke(
            Command(resume={**answer, "inputs": inputs}), CONFIG, version="v2"
        )

    assert not exported.parent.exists()
    assert await _in_review(graph) == [draft]

    # The run still takes a valid answer.
    await _decide(graph, Decision(action="approve"))
    assert exported.exists()


def test_only_the_review_leads_to_export(graph: LetterGraph) -> None:
    edges = graph.get_graph().edges
    assert {edge.source for edge in edges if edge.target == "export"} == {"review"}


def test_a_run_from_before_the_correction_can_be_corrected() -> None:
    """It doesn't have the number of corrections yet."""
    old: LetterState = {
        "paragraphs": [{"facts": ["F1"], "text": "Seit 2018 baue ich Webanwendungen."}],
        "problems": ["paragraph 1: the number 2018 is not in any fact"],
    }
    assert after_check(old) == "fix"
