"""The model of the demo that reads a CV and leads the interview. It asks nobody."""

import json
import re
from collections.abc import Sequence

from job_match_agent.llm.chat import (
    AssistantMessage,
    ChatResult,
    JsonObject,
    Message,
    ToolSpec,
)
from pydantic import BaseModel, ConfigDict, JsonValue, TypeAdapter

from cover_letter_agent.cv.career import RULES
from cover_letter_agent.demo.files import CAREER_FILE, PROFILE_FILE, SENTENCES_FILE


class _Recorded(BaseModel):
    """The sentences of one topic."""

    model_config = ConfigDict(extra="forbid")

    question: str  # the first one of the topic. The request for this topic has it too
    facts: list[JsonValue]  # in the form in which a model answers


_SENTENCES = TypeAdapter(list[_Recorded])
_QUESTION = "What was it for, and what did you do yourself?"


class RecordedReader:
    """Always gives her profile, her career and her sentences, whatever you type.

    After that comes the same check as for every model. It drops what the CV doesn't
    show, and marks what the answers don't say.
    """

    async def chat(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec] = (),
        response_format: JsonObject | None = None,
    ) -> ChatResult:
        rules, request = messages[0].content, messages[-1].content
        return ChatResult(
            message=AssistantMessage(content=_answer(rules, request)),
            done_reason="stop",
            prompt_tokens=0,
            cached_prompt_tokens=0,
            output_tokens=0,
            duration_s=0.0,
        )


def _answer(rules: str, request: str) -> str:
    if rules == RULES.read_text("utf-8"):
        return CAREER_FILE.read_text("utf-8")
    if "<known_facts>" in request:
        return json.dumps({"facts": _facts(request)})
    if numbers := re.findall(r'<station number="(\d+)">', request):
        # The stations that you have added yourself. Hers have their questions already.
        asked = [{"station": int(n), "questions": [_QUESTION]} for n in numbers]
        return json.dumps({"stations": asked})
    return PROFILE_FILE.read_text("utf-8")


def _facts(request: str) -> list[JsonValue]:
    """Empty for a topic that isn't one of hers."""
    recorded = _SENTENCES.validate_json(SENTENCES_FILE.read_bytes())
    return next((topic.facts for topic in recorded if topic.question in request), [])
