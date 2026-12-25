"""The order of the steps, and nothing else."""

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Checkpointer

from cover_letter_agent.workflow.state import LetterState
from cover_letter_agent.workflow.steps import LetterSteps, after_check, after_review

type LetterGraph = CompiledStateGraph[LetterState, None, LetterState, LetterState]


def build_graph(steps: LetterSteps, saver: Checkpointer) -> LetterGraph:
    """Only an approved review leads to ``export``. An edit is not an approval."""
    builder = StateGraph(LetterState)
    builder.add_node("draft", steps.draft)
    builder.add_node("check", steps.check)
    builder.add_node("fix", steps.fix)
    builder.add_node("review", steps.review)
    builder.add_node("export", steps.export)

    builder.add_edge(START, "draft")
    builder.add_edge("draft", "check")
    builder.add_conditional_edges("check", after_check, ["fix", "review"])
    builder.add_edge("fix", "check")
    builder.add_conditional_edges(
        "review",
        after_review,
        {"approve": "export", "edit": "check", "send_back": "draft"},
    )
    builder.add_edge("export", END)
    return builder.compile(checkpointer=saver)
