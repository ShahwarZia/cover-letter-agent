import asyncio
import json
import traceback

import httpx
import pytest
from job_match_agent.llm.chat import (
    AssistantMessage,
    ChatModel,
    JsonObject,
    Message,
    SystemMessage,
    ToolSpec,
    UserMessage,
)
from job_match_agent.llm.ollama import OllamaChat
from pydantic import SecretStr

from cover_letter_agent.events import (
    AsksModel,
    AsksOnceMore,
    Event,
    NoAnswer,
    NoSchema,
)
from cover_letter_agent.llm.client import OpenAIChat, ServiceError

pytestmark = pytest.mark.anyio

KEY = "xq7-Zw93-Kv55-Tb18"
FACT = "F1: Ich habe eine Webanwendung für Werkstätten mitentwickelt."
MESSAGES: list[Message] = [
    SystemMessage(content="Write a letter. Answer with JSON only."),
    UserMessage(content=f"<facts>\n{FACT}\n</facts>"),
]
SCHEMA: JsonObject = {"type": "object", "required": ["paragraphs"]}
LETTER = '{"paragraphs": ["seit 2022"]}'


def _answer(content: str | None = LETTER, reason: str = "stop") -> httpx.Response:
    choice = {"message": {"content": content}, "finish_reason": reason}
    usage = {"prompt_tokens": 700, "completion_tokens": 90, "total_tokens": 790}
    return httpx.Response(200, json={"choices": [choice], "usage": usage})


def _google_error(status: int, message: str) -> httpx.Response:
    return httpx.Response(status, json=[{"error": {"message": message}}])


def _openai_error(status: int, message: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"message": message}})


class Service:
    """Gives the prepared answers in turn. Records the requests and the events."""

    def __init__(self, *answers: httpx.Response | Exception) -> None:
        self._answers = iter(answers)
        self.requests: list[httpx.Request] = []
        self.events: list[Event] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = next(self._answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def client(self, *models: str, key: str = KEY) -> OpenAIChat:
        return OpenAIChat(
            base_url="https://llm.example/v1beta/openai",
            models=models,
            api_key=SecretStr(key),
            report=self.events.append,
            transport=httpx.MockTransport(self),
        )

    @property
    def bodies(self) -> list[JsonObject]:
        return [json.loads(request.content) for request in self.requests]

    @property
    def asked(self) -> list[object]:
        """The models, in the order of the requests."""
        return [body["model"] for body in self.bodies]


@pytest.fixture(autouse=True)
def pauses(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The pauses in seconds. They are recorded, no test waits."""
    recorded: list[float] = []

    async def sleep(seconds: float) -> None:
        recorded.append(seconds)

    monkeypatch.setattr("cover_letter_agent.llm.client.sleep", sleep)
    return recorded


async def _error(service: Service, *models: str) -> str:
    """The message of the error. No event and no traceback shows a secret."""
    with pytest.raises(ServiceError) as caught:
        await service.client(*models).chat(MESSAGES, response_format=SCHEMA)
    events = map(str, service.events)  # with all their values
    shown = "".join([*events, *traceback.format_exception(caught.value)])
    for secret in (KEY[:4], KEY[-4:], "Werkstätten", "seit 2022"):
        assert secret not in shown
    return str(caught.value)


def test_both_clients_fit_into_the_slot() -> None:
    """mypy checks this: a class that doesn't fit is an error there."""
    clients: list[type[ChatModel]] = [OpenAIChat, OllamaChat]
    assert len(clients) == 2


async def test_the_request_and_the_answer() -> None:
    service = Service(_answer())
    result = await service.client("first").chat(MESSAGES, response_format=SCHEMA)

    [request] = service.requests
    assert request.url == "https://llm.example/v1beta/openai/chat/completions"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert service.bodies == [
        {
            "model": "first",
            "messages": [
                {"role": "system", "content": MESSAGES[0].content},
                {"role": "user", "content": MESSAGES[1].content},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": SCHEMA},
            },
        }
    ]
    assert result.message == AssistantMessage(content=LETTER)
    assert (result.prompt_tokens, result.output_tokens) == (700, 90)
    assert service.events == [AsksModel("first")]


async def test_without_a_schema_the_answer_can_be_any_text() -> None:
    choice = {"message": {"content": "Guten Tag"}}  # some services send no more
    service = Service(httpx.Response(200, json={"choices": [choice]}))
    result = await service.client("first").chat(MESSAGES)
    assert result.message.content == "Guten Tag"
    assert "response_format" not in service.bodies[0]


async def test_only_the_json_of_an_answer_is_kept() -> None:
    service = Service(_answer(f"Here is the letter:\n```json\n{LETTER}\n```"))
    result = await service.client("first").chat(MESSAGES, response_format=SCHEMA)
    assert result.message.content == LETTER


async def test_tools_are_refused() -> None:
    tool = ToolSpec(name="search", description="", parameters={})
    with pytest.raises(ValueError, match="takes no tools"):
        await Service().client("first").chat(MESSAGES, tools=[tool])


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        (_google_error(404, "models/first is not found"), "HTTP 404"),
        (_google_error(429, "You exceeded your current quota"), "HTTP 429"),
        (_openai_error(500, "Internal error"), "HTTP 500"),
        (httpx.Response(503, text="<html>"), "HTTP 503"),
        (_answer(""), "an empty answer"),
        (_answer(None), "an empty answer"),
        (_answer(LETTER[:20], "length"), "an answer that was cut off"),
        (_answer(None, "content_filter"), "an answer that was cut off"),
        (_answer("seit 2022 arbeite ich"), "an answer that isn't JSON"),
        (_answer(LETTER[:20]), "an answer that isn't JSON"),
        (httpx.Response(200, text="seit 2022"), "an answer that can't be read"),
        (httpx.Response(200, json={"choices": []}), "an answer that can't be read"),
    ],
)
async def test_the_next_model_takes_over(answer: httpx.Response, problem: str) -> None:
    service = Service(answer, _answer())
    result = await service.client("first", "second").chat(
        MESSAGES, response_format=SCHEMA
    )
    assert result.message.content == LETTER
    assert service.asked == ["first", "second"]
    assert service.events == [
        AsksModel("first"),
        NoAnswer("first", problem, next_model="second"),
    ]


async def test_a_model_that_never_answers_is_left_after_the_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("cover_letter_agent.llm.client.ANSWER_TIMEOUT", 0.01)
    events: list[Event] = []

    async def answer(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["model"] == "first":
            await asyncio.Event().wait()
        return _answer()

    client = OpenAIChat(
        base_url="https://llm.example/v1",
        models=("first", "second"),
        api_key=SecretStr(KEY),
        report=events.append,
        transport=httpx.MockTransport(answer),
    )
    await client.chat(MESSAGES)
    assert events[1:] == [
        NoAnswer("first", "no answer within 0 s", next_model="second")
    ]


async def test_only_the_overloaded_models_are_asked_again(pauses: list[float]) -> None:
    service = Service(
        _google_error(503, "The model is overloaded"),
        _google_error(404, "models/b is not found"),
        _google_error(429, "You exceeded your current quota"),
        _google_error(503, "The model is overloaded"),
        _answer(),
    )
    await service.client("a", "b", "c").chat(MESSAGES, response_format=SCHEMA)
    assert service.asked == ["a", "b", "c", "a", "c"]
    assert pauses == [10.0]
    assert service.events == [
        AsksModel("a"),
        NoAnswer("a", "HTTP 503", next_model="b"),
        NoAnswer("b", "HTTP 404", next_model="c"),
        NoAnswer("c", "HTTP 429", next_model=None),
        AsksOnceMore(("a", "c"), pause=10.0),
        NoAnswer("a", "HTTP 503", next_model="c"),
    ]


async def test_after_the_second_round_it_gives_up(pauses: list[float]) -> None:
    overloaded = _google_error(503, "The model is overloaded")
    service = Service(overloaded, overloaded, overloaded, _answer(""))
    assert await _error(service, "a", "b") == (
        "no model gave a usable answer (a: HTTP 503, b: an empty answer)"
    )
    assert service.asked == ["a", "b", "a", "b"]
    assert pauses == [10.0]


async def test_without_an_overloaded_model_there_is_no_second_round(
    pauses: list[float],
) -> None:
    service = Service(_google_error(404, "models/a is not found"), _answer(""))
    assert await _error(service, "a", "b") == (
        "no model gave a usable answer (a: HTTP 404, b: an empty answer). "
        "Check LLM_MODEL and LLM_BASE_URL in .env"
    )
    assert pauses == []


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        pytest.param(
            _google_error(400, "API key not valid. Please pass a valid API key."),
            "HTTP 400: API key not valid. Please pass a valid API key. "
            "Check LLM_API_KEY and LLM_MODEL in .env",
            id="google-wrong-key",
        ),
        pytest.param(
            _openai_error(401, f"Incorrect API key: {KEY[:4]}***. See the docs."),
            "HTTP 401. Check LLM_API_KEY in .env",
            id="first-characters-of-the-key",
        ),
        pytest.param(
            _openai_error(401, f"Your api key: ****{KEY[-4:]} is invalid"),
            "HTTP 401. Check LLM_API_KEY in .env",
            id="last-characters-of-the-key",
        ),
        pytest.param(
            _openai_error(400, f"Invalid value: '{FACT[:40]}'"),
            "HTTP 400. Check LLM_API_KEY and LLM_MODEL in .env",
            id="part-of-the-prompt",
        ),
        pytest.param(
            _openai_error(403, "No access\x1b[2J\nto this model"),
            "HTTP 403: No access[2J to this model. "
            "Check LLM_API_KEY and LLM_MODEL in .env",
            id="escape-sequence",
        ),
        pytest.param(
            _openai_error(400, "x" * 301),
            f"HTTP 400: {'x' * 300}. Check LLM_API_KEY and LLM_MODEL in .env",
            id="long-text",
        ),
        pytest.param(
            httpx.Response(402, json={"error": "Insufficient balance"}),
            "HTTP 402. Check the settings in .env",
            id="another-form",
        ),
        pytest.param(
            httpx.Response(301, headers={"Location": "https://www.llm.example"}),
            "HTTP 301. Check the settings in .env",
            id="redirect",
        ),
    ],
)
async def test_a_refusal_ends_it_at_once(answer: httpx.Response, problem: str) -> None:
    service = Service(answer)
    assert await _error(service, "first", "second") == f"first: {problem}"
    assert service.asked == ["first"]


async def test_even_a_key_with_an_umlaut_is_refused_by_the_service() -> None:
    """Not by httpx, whose error would hold the whole key."""
    service = Service(_openai_error(401, "Invalid API key"))
    with pytest.raises(ServiceError, match="^first: HTTP 401"):
        await service.client("first", key="Schlüssel").chat(MESSAGES)
    assert service.requests[0].headers["Authorization"] == "Bearer Schlüssel"


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("Name or service not known"),
        httpx.ConnectTimeout(""),
        httpx.LocalProtocolError(f"Illegal header value b'Bearer {KEY}'"),
    ],
)
async def test_a_failed_connection_ends_it_at_once(error: httpx.RequestError) -> None:
    service = Service(error)
    assert await _error(service, "first", "second") == (
        f"the connection to llm.example failed ({type(error).__name__}). "
        "Check your network and LLM_BASE_URL in .env"
    )
    assert service.asked == ["first"]


async def test_a_model_that_takes_no_schema_is_asked_without_it() -> None:
    refusal = _openai_error(400, "This response_format type is unavailable now")
    service = Service(refusal, _answer(), _answer())
    client = service.client("first", "second")
    result = await client.chat(MESSAGES, response_format=SCHEMA)
    assert result.message.content == LETTER
    assert service.events == [AsksModel("first"), NoSchema("first")]

    # From now on it is asked without one at once.
    await client.chat(MESSAGES, response_format=SCHEMA)
    assert service.asked == ["first", "first", "first"]
    schemas = ["response_format" in body for body in service.bodies]
    assert schemas == [True, False, False]
