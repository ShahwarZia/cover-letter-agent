"""Asks a model for an answer in a certain form."""

import json

from job_match_agent.llm.chat import (
    ChatModel,
    JsonObject,
    SystemMessage,
    UserMessage,
)
from job_match_agent.schema import compact_errors
from pydantic import BaseModel, JsonValue, ValidationError

from cover_letter_agent.llm.client import ServiceError


async def ask[T: BaseModel](
    chat: ChatModel, rules: str, text: str, schema: JsonObject, form: type[T]
) -> T:
    """The answer to ``text``, read as ``form``.

    The schema stands in the text too, because not every model takes one. Raises
    ``ServiceError``, which never quotes the answer.
    """
    schema_json = json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
    result = await chat.chat(
        [
            SystemMessage(content=rules),
            UserMessage(content=f"{text}\n\nThe schema of your JSON:\n{schema_json}"),
        ],
        response_format=schema,
    )
    try:
        return form.model_validate_json(result.message.content)
    except ValidationError as exc:
        # "from None", because the text of a ValidationError quotes the answer.
        raise ServiceError(
            f"the model's answer has the wrong form: {compact_errors(exc)}"
        ) from None


def object_schema(**properties: JsonValue) -> JsonObject:
    """All of the properties are required, and there are no others."""
    return {
        "type": "object",
        "properties": properties,
        "required": [*properties],
        "additionalProperties": False,
    }


def list_schema(items: JsonValue, *, most: int, least: int = 0) -> JsonObject:
    return {"type": "array", "items": items, "minItems": least, "maxItems": most}
