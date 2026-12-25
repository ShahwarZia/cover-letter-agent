import json
import traceback
from collections.abc import Sequence

import pytest
from job_match_agent.llm.chat import (
    AssistantMessage,
    ChatResult,
    JsonObject,
    Message,
    SystemMessage,
    ToolSpec,
    UserMessage,
)

from cover_letter_agent.inputs.load import load_sample
from cover_letter_agent.llm.client import ServiceError
from cover_letter_agent.writer.model import ModelWriter
from cover_letter_agent.writer.prompt import system_prompt, user_prompt
from cover_letter_agent.writer.types import (
    Draft,
    LetterRequest,
    Paragraph,
    WriterError,
)

pytestmark = pytest.mark.anyio

SAMPLE = load_sample()
REQUEST = LetterRequest(
    job=SAMPLE.job,
    languages=SAMPLE.profile.languages,
    facts={"F1": "Ich habe für Werkstätten entwickelt.", "F2": "Ich lerne Rust."},
    places={},
    previous="",
    comment="",
    problems=(),
)


class FakeChat:
    """Gives one answer, or an error. Records what it was asked."""

    def __init__(self, answer: str | ServiceError) -> None:
        self._answer = answer
        self.messages: list[Message] = []
        self.schema: JsonObject | None = None

    async def chat(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec] = (),
        response_format: JsonObject | None = None,
    ) -> ChatResult:
        self.messages = list(messages)
        self.schema = response_format
        if isinstance(self._answer, ServiceError):
            raise self._answer
        return ChatResult(
            message=AssistantMessage(content=self._answer),
            done_reason="stop",
            prompt_tokens=0,
            cached_prompt_tokens=0,
            output_tokens=0,
            duration_s=0.0,
        )


def _answer(text: str, *, gaps: Sequence[str] = ()) -> str:
    paragraphs = [{"facts": ["F1", "F2"], "text": text}]
    return json.dumps({"gaps": gaps, "paragraphs": paragraphs})


async def test_the_model_gets_the_prompt_and_can_only_name_my_facts() -> None:
    chat = FakeChat(_answer("seit 2022", gaps=["Kubernetes"]))
    draft = await ModelWriter(chat).write(REQUEST)

    assert draft == Draft(
        paragraphs=(Paragraph(facts=("F1", "F2"), text="seit 2022"),),
        gaps=("Kubernetes",),
    )
    assert chat.messages == [
        SystemMessage(content=system_prompt(REQUEST.languages)),
        UserMessage(content=user_prompt(REQUEST)),
    ]
    fact_ids = {"type": "string", "enum": ["F1", "F2", "L1"]}
    assert chat.schema == {
        "type": "object",
        "properties": {
            "gaps": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
            "paragraphs": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "facts": {"type": "array", "items": fact_ids, "minItems": 1},
                        "text": {"type": "string"},
                    },
                    "required": ["facts", "text"],
                    "additionalProperties": False,
                },
                "minItems": 2,
                "maxItems": 4,
            },
        },
        "required": ["gaps", "paragraphs"],
        "additionalProperties": False,
    }


async def test_the_answer_is_cleaned_and_keeps_its_line_breaks() -> None:
    chat = FakeChat(
        json.dumps(
            {
                "gaps": ["Kuber\x1b[2Jnetes", "Go\nund Rust"],
                "paragraphs": [
                    {"facts": ["F1\x07"], "text": "\nseit\x1b 2022\r\n- Vue\u202e 3\n"}
                ],
            }
        )
    )
    assert await ModelWriter(chat).write(REQUEST) == Draft(
        paragraphs=(Paragraph(facts=("F1",), text="seit 2022\n- Vue 3"),),
        gaps=("Kuber[2Jnetes", "Go und Rust"),
    )


async def test_an_error_of_the_service_is_a_writer_error() -> None:
    chat = FakeChat(ServiceError("first: HTTP 401. Check LLM_API_KEY in .env"))
    with pytest.raises(WriterError, match="^first: HTTP 401. Check LLM_API_KEY in"):
        await ModelWriter(chat).write(REQUEST)


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ('{"text": "Werkstätten"}', "gaps: Field required"),
        ('{"gaps": [], "paragraphs": []}', "paragraphs: Tuple should have at least 1"),
        (_answer("Werkstätten").replace('["F1", "F2"]', "7"), "paragraphs.0.facts: "),
        (_answer("\x1b\n "), "text: String should have at least 1 character"),
        ("Werkstätten", "Invalid JSON"),
    ],
)
async def test_an_answer_in_the_wrong_form(answer: str, problem: str) -> None:
    with pytest.raises(WriterError) as caught:
        await ModelWriter(FakeChat(answer)).write(REQUEST)
    assert str(caught.value).startswith("the model's answer has the wrong form: ")
    assert problem in str(caught.value)
    # Not even a traceback shows the letter.
    assert "Werkstätten" not in "".join(traceback.format_exception(caught.value))
