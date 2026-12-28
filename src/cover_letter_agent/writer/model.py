"""The writer for real job ads: it asks a model."""

from collections.abc import Iterable

from job_match_agent.llm.chat import (
    ChatModel,
    JsonObject,
    SystemMessage,
    UserMessage,
)
from job_match_agent.output import clean
from job_match_agent.schema import compact_errors
from pydantic import JsonValue, ValidationError

from cover_letter_agent.llm.client import ServiceError
from cover_letter_agent.text import clean_lines
from cover_letter_agent.writer.prompt import all_facts, system_prompt, user_prompt
from cover_letter_agent.writer.types import (
    Draft,
    LetterRequest,
    Paragraph,
    WriterError,
)


class ModelWriter:
    """The model has to name the facts of each paragraph.

    So you see where a sentence comes from, and the code can check it.
    """

    def __init__(self, chat: ChatModel) -> None:
        self._chat = chat

    async def write(self, request: LetterRequest) -> Draft:
        """Raises ``WriterError``."""
        try:
            result = await self._chat.chat(
                [
                    SystemMessage(content=system_prompt(request.languages)),
                    UserMessage(content=user_prompt(request)),
                ],
                response_format=_schema(
                    [*all_facts(request.facts, request.languages), *request.typed]
                ),
            )
        except ServiceError as exc:
            raise WriterError(str(exc)) from exc
        try:
            return _cleaned(Draft.model_validate_json(result.message.content))
        except ValidationError as exc:
            # "from None", because the text of a ValidationError quotes the letter.
            raise WriterError(
                f"the model's answer has the wrong form: {compact_errors(exc)}"
            ) from None


def _schema(fact_ids: Iterable[str]) -> JsonObject:
    """The form of a ``Draft``. A paragraph can only name facts that exist.

    The facts stand before the text, so that the model picks them first and then
    writes about them.
    """
    paragraph = _object(
        facts={
            "type": "array",
            "items": {"type": "string", "enum": [*fact_ids]},
            "minItems": 1,
        },
        text={"type": "string"},
    )
    return _object(
        gaps={"type": "array", "items": {"type": "string"}, "maxItems": 5},
        paragraphs={"type": "array", "items": paragraph, "minItems": 2, "maxItems": 4},
    )


def _object(**properties: JsonValue) -> JsonObject:
    return {
        "type": "object",
        "properties": properties,
        "required": [*properties],
        "additionalProperties": False,
    }


def _cleaned(draft: Draft) -> Draft:
    """Without control characters, because the letter is printed to a terminal."""
    return Draft(
        paragraphs=tuple(
            Paragraph(
                facts=tuple(clean(fact_id) for fact_id in paragraph.facts),
                text=clean_lines(paragraph.text).strip(),
            )
            for paragraph in draft.paragraphs
        ),
        gaps=tuple(clean(gap) for gap in draft.gaps),
    )
