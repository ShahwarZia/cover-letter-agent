"""The model of the demo that reads a CV. It asks nobody."""

from collections.abc import Sequence

from job_match_agent.llm.chat import (
    AssistantMessage,
    ChatResult,
    JsonObject,
    Message,
    ToolSpec,
)

from cover_letter_agent.demo.files import PROFILE_FILE


class RecordedReader:
    """Always gives her profile, whatever the CV says.

    After that comes the same check as for every model. It drops what the CV doesn't
    show, so another CV gives another profile.
    """

    async def chat(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec] = (),
        response_format: JsonObject | None = None,
    ) -> ChatResult:
        return ChatResult(
            message=AssistantMessage(content=PROFILE_FILE.read_text("utf-8")),
            done_reason="stop",
            prompt_tokens=0,
            cached_prompt_tokens=0,
            output_tokens=0,
            duration_s=0.0,
        )
