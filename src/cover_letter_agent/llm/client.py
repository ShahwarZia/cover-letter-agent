"""Asks a model over an OpenAI-compatible API (``POST /chat/completions``)."""

import json
import re
import time
from asyncio import sleep, timeout
from collections.abc import Sequence

import httpx
from job_match_agent.llm.chat import (
    AssistantMessage,
    ChatResult,
    JsonObject,
    Message,
    ToolSpec,
)
from job_match_agent.output import clean
from pydantic import BaseModel, Field, SecretStr, ValidationError

from cover_letter_agent.events import (
    AsksModel,
    AsksOnceMore,
    NoAnswer,
    NoSchema,
    Report,
)

CONNECT_TIMEOUT = 10.0  # seconds
ANSWER_TIMEOUT = 120.0  # for one whole answer
PAUSE = 10.0  # before the overloaded models are asked again

# What to check in .env after a refusal. Google answers a wrong key with 400.
_CHECK = {
    400: "LLM_API_KEY and LLM_MODEL",
    401: "LLM_API_KEY",
    403: "LLM_API_KEY and LLM_MODEL",
}


class ServiceError(Exception):
    """No model gave a usable answer. The message says why.

    It never holds the key, the prompt or the answer.
    """


class _NoAnswerError(Exception):
    """One model gave no usable answer, so the next one takes over."""

    def __init__(self, reason: str, *, overloaded: bool = False) -> None:
        super().__init__(reason)
        self.overloaded = overloaded  # so it may answer a bit later


class OpenAIChat:
    """``ChatModel`` for any service with an OpenAI-compatible API.

    Takes several models, because free ones are often overloaded. ``report`` gets
    an event at the start and for each try that failed, so that you see which model
    you are waiting for.
    """

    def __init__(
        self,
        *,
        base_url: str,
        models: tuple[str, ...],
        api_key: SecretStr,
        report: Report,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url
        self._models = models
        self._api_key = api_key
        self._report = report
        self._transport = transport
        self._without_schema: set[str] = set()  # the models that refused one

    async def chat(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec] = (),
        response_format: JsonObject | None = None,
    ) -> ChatResult:
        """The first usable answer. With ``response_format`` it is JSON.

        Not every service enforces the schema, so the JSON can still have another
        form. Raises ``ServiceError``.
        """
        if tools:
            raise ValueError("OpenAIChat takes no tools, because no writer needs them")
        models = self._models
        self._report(AsksModel(models[0]))
        problems: dict[str, _NoAnswerError] = {}
        # Two rounds: all models, and after a pause the overloaded ones once more.
        for pause in (0.0, PAUSE):
            if pause and models:
                self._report(AsksOnceMore(models, pause))
                await sleep(pause)
            for number, model in enumerate(models, start=1):
                try:
                    return await self._ask(model, messages, response_format)
                except _NoAnswerError as exc:
                    problems[model] = exc
                    next_model = models[number] if number < len(models) else None
                    self._report(NoAnswer(model, str(exc), next_model))
            models = tuple(model for model in models if problems[model].overloaded)

        reasons = ", ".join(f"{model}: {exc}" for model, exc in problems.items())
        unknown = "HTTP 404" in reasons
        hint = ". Check LLM_MODEL and LLM_BASE_URL in .env" if unknown else ""
        raise ServiceError(f"no model gave a usable answer ({reasons}){hint}")

    async def _ask(
        self, model: str, messages: Sequence[Message], schema: JsonObject | None
    ) -> ChatResult:
        """Raises ``_NoAnswerError`` if the next model can help, or ``ServiceError``."""
        start = time.monotonic()
        response = await self._send(model, messages, schema)
        status = response.status_code
        if status in (404, 429) or status >= 500:
            raise _NoAnswerError(f"HTTP {status}", overloaded=status != 404)
        if not response.is_success:
            reason = self._reason(response, messages)
            check = _CHECK.get(status, "the settings")
            raise ServiceError(f"{model}: HTTP {status}{reason}. Check {check} in .env")
        return _read(response, schema is not None, time.monotonic() - start)

    async def _send(
        self, model: str, messages: Sequence[Message], schema: JsonObject | None
    ) -> httpx.Response:
        """If the model takes no schema, asks once more without it.

        The prompt has to ask for JSON anyway, so the answer can still be right.
        """
        body: JsonObject = {
            "model": model,
            "messages": [
                {"role": message.role, "content": message.content}
                for message in messages
            ],
        }
        if schema is None or model in self._without_schema:
            return await self._post(body)
        response = await self._post(body | {"response_format": _format(schema)})
        if not _refuses_the_schema(response):
            return response
        self._report(NoSchema(model))
        self._without_schema.add(model)
        return await self._post(body)

    async def _post(self, body: JsonObject) -> httpx.Response:
        key = self._api_key.get_secret_value()
        try:
            async with (
                # For the whole answer. The limit of httpx would start again with
                # each part of it, and some services send empty lines while you wait.
                timeout(ANSWER_TIMEOUT),
                httpx.AsyncClient(
                    base_url=self._base_url,
                    # As bytes: for a text with an "ü" in it, httpx raises an error
                    # that holds the whole key, and LangGraph would save it.
                    headers={b"Authorization": f"Bearer {key}".encode()},
                    timeout=httpx.Timeout(None, connect=CONNECT_TIMEOUT),
                    transport=self._transport,
                ) as http,
            ):
                return await http.post("/chat/completions", json=body)
        except TimeoutError:
            reason = f"no answer within {ANSWER_TIMEOUT:.0f} s"
            raise _NoAnswerError(reason) from None
        except httpx.RequestError as exc:
            # Only the name of the error, because its text can quote the key.
            raise ServiceError(
                f"the connection to {httpx.URL(self._base_url).host} failed "
                f"({type(exc).__name__}). Check your network and LLM_BASE_URL in .env"
            ) from None

    def _reason(self, response: httpx.Response, messages: Sequence[Message]) -> str:
        """The service's own words, or nothing if they quote the key or the prompt.

        OpenAI, for example, quotes the first and the last characters of a wrong key.
        """
        said = _error_text(response)
        key = self._api_key.get_secret_value()
        prompt = "\n".join(message.content for message in messages)
        if not said or _quotes(said, key, 4) or _quotes(said, prompt, 20):
            return ""
        return f": {said[:300]}"


class _Message(BaseModel):
    content: str | None = None


class _Choice(BaseModel):
    message: _Message
    finish_reason: str | None = None


class _Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0


class _Reply(BaseModel):
    """The parts of an answer that this client reads."""

    choices: list[_Choice] = Field(min_length=1)
    usage: _Usage | None = None


def _format(schema: JsonObject) -> JsonObject:
    return {
        "type": "json_schema",
        "json_schema": {"name": "answer", "strict": True, "schema": schema},
    }


def _refuses_the_schema(response: httpx.Response) -> bool:
    return response.status_code == 400 and bool(
        re.search("schema|response_format", response.text, re.IGNORECASE)
    )


def _read(response: httpx.Response, as_json: bool, duration_s: float) -> ChatResult:
    """Raises ``_NoAnswerError`` if the answer is of no use."""
    try:
        reply = _Reply.model_validate_json(response.content)
    except ValidationError:
        raise _NoAnswerError("an answer that can't be read") from None
    choice, usage = reply.choices[0], reply.usage or _Usage()
    text = (choice.message.content or "").strip()
    if choice.finish_reason in ("length", "content_filter"):
        raise _NoAnswerError("an answer that was cut off")
    if not text:
        raise _NoAnswerError("an empty answer")
    return ChatResult(
        message=AssistantMessage(content=_only_json(text) if as_json else text),
        done_reason=choice.finish_reason or "",
        prompt_tokens=usage.prompt_tokens,
        cached_prompt_tokens=0,  # not every service says it, and nobody here reads it
        output_tokens=usage.completion_tokens,
        duration_s=duration_s,
    )


def _only_json(text: str) -> str:
    """Drops the ```json that some models write around it."""
    found = text[text.find("{") : text.rfind("}") + 1]
    try:
        json.loads(found)
    except ValueError:
        raise _NoAnswerError("an answer that isn't JSON") from None
    return found


def _error_text(response: httpx.Response) -> str:
    """Empty if the error doesn't have the usual form."""
    try:
        body = response.json()
        # Google sends a list with one error, OpenAI only the error.
        error = body[0]["error"] if isinstance(body, list) else body["error"]
        return clean(str(error["message"])).strip().rstrip(".")
    except ValueError, LookupError, TypeError:
        return ""


def _quotes(text: str, secret: str, length: int) -> bool:
    """Whether ``text`` holds ``length`` characters in a row from ``secret``."""
    starts = range(len(secret) - length + 1)
    return any(secret[start : start + length] in text for start in starts)
