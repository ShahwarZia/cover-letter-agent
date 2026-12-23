import inspect
from pathlib import Path
from typing import TypedDict

import job_match_agent
import pytest
from jobsuche_client import JobsucheClient
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

import cover_letter_agent


def test_imports() -> None:
    assert cover_letter_agent.__name__ == "cover_letter_agent"
    assert job_match_agent.__name__ == "job_match_agent"
    assert inspect.isclass(JobsucheClient)


class LetterState(TypedDict):
    draft: str
    letter: str


# async def, as the app's steps will be: job-match-agent's Ollama client is async.
# LangGraph runs plain def steps in a thread instead.
async def write(state: LetterState) -> dict[str, str]:
    return {"draft": "first draft"}


async def review(state: LetterState) -> dict[str, str]:
    return {"letter": interrupt(state["draft"])}


@pytest.mark.anyio
async def test_pause_and_resume_from_a_saved_file(tmp_path: Path) -> None:
    """A run pauses in review and resumes from its SQLite file.

    LangGraph's PyPI page lists Python only up to 3.13. This test shows that
    it runs on 3.14.
    """
    builder = StateGraph(LetterState)
    builder.add_node("write", write)
    builder.add_node("review", review)
    builder.add_edge(START, "write")
    builder.add_edge("write", "review")
    builder.add_edge("review", END)

    runs = str(tmp_path / "runs.db")
    config: RunnableConfig = {"configurable": {"thread_id": "smoke"}}

    async with AsyncSqliteSaver.from_conn_string(runs) as saver:
        graph = builder.compile(checkpointer=saver)
        paused = await graph.ainvoke({"draft": "", "letter": ""}, config, version="v2")
    assert [pause.value for pause in paused.interrupts] == ["first draft"]

    # A new saver and a newly compiled graph: only the file carries the run over.
    async with AsyncSqliteSaver.from_conn_string(runs) as saver:
        graph = builder.compile(checkpointer=saver)
        done = await graph.ainvoke(Command(resume="my version"), config, version="v2")
    assert done.value == {"draft": "first draft", "letter": "my version"}
