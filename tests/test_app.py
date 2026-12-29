import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from functools import partial

import httpx
import pytest
from ba import REF, FakeBA, local_client
from fastapi.testclient import TestClient
from httpx2 import Response  # the answers of TestClient
from job_match_agent.board import JobBoard
from jobsuche_client import JobsucheClient

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.sources import my_sources
from cover_letter_agent.cli import main
from cover_letter_agent.inputs.load import SAMPLES
from cover_letter_agent.llm.client import OpenAIChat
from cover_letter_agent.paths import profile_file


@pytest.mark.usefixtures("sample_files")
def test_one_job_board_is_open_as_long_as_the_server_runs() -> None:
    log: list[str] = []

    @asynccontextmanager
    async def open_board() -> AsyncIterator[JobBoard]:
        log.append("opened")
        async with FakeBA().open() as client:
            yield client
        log.append("closed")

    with local_client(create_app(replace(my_sources(), open_board=open_board))) as api:
        for _ in range(2):
            assert api.post("/jobs/search", json={}).status_code == 200
        assert log == ["opened"]
    assert log == ["opened", "closed"]


def test_by_default_it_asks_the_ba_with_my_saved_profile(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The profile is read at each search, and never changed."""

    def search(where: str | None = None) -> Response:
        return api.post("/jobs/search", json={"where": where})

    def client(*, timeout: float, max_retries: int) -> JobsucheClient:
        assert (timeout, max_retries) == (10.0, 1)
        return FakeBA().open()

    monkeypatch.setattr("cover_letter_agent.api.board.JobsucheClient", client)
    file = profile_file()
    with local_client(create_app(my_sources())) as api:
        missing = search()

        file.parent.mkdir()
        (SAMPLES / "profile.json").copy(file)
        saved = file.read_bytes()
        assert search("Ulm").json()["search"]["where"] == "Ulm"
        assert search().json()["search"]["where"] == "Berlin"
        assert file.read_bytes() == saved

        file.write_bytes(saved.replace(b'"radius_km": 25', b'"radius_km": 250'))
        damaged = search()

    assert (missing.status_code, damaged.status_code) == (409, 409)
    assert missing.json() == {
        "detail": "there is no profile that can be used, make one from your CV or save "
        "one with job-match-mcp"
    }
    assert damaged.json() == {
        "detail": "your saved profile is damaged, the terminal says why"
    }
    # Only the terminal says what is wrong.
    assert caplog.messages == [
        f"{file}: no profile yet, make one from your CV or save one with "
        "job-match-mcp first",
        f"{file}: radius_km: Input should be less than or equal to 100",
    ]


def _write_letter(request: httpx.Request) -> httpx.Response:
    paragraph = {"facts": ["F1"], "text": "Seit 2022 baue ich Webanwendungen."}
    letter = json.dumps({"paragraphs": [paragraph], "gaps": []})
    return httpx.Response(200, json={"choices": [{"message": {"content": letter}}]})


@pytest.mark.usefixtures("sample_files")
def test_by_default_it_shares_the_letters_with_the_terminal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Both save them in my data folder, and the model in my settings writes them."""
    ba = FakeBA()
    monkeypatch.setattr(
        "cover_letter_agent.api.board.JobsucheClient", lambda **_: ba.open()
    )
    model = partial(OpenAIChat, transport=httpx.MockTransport(_write_letter))
    monkeypatch.setattr("cover_letter_agent.my_runs.OpenAIChat", model)

    with local_client(create_app(my_sources())) as api:
        run_id = api.post("/letters", json={"ref": REF}).json()["run_id"]
        for _ in range(500):
            if api.get(f"/letters/{run_id}").json()["state"]["kind"] == "review":
                break
            time.sleep(0.01)
    assert main(["list"]) == 0
    assert capsys.readouterr().out.startswith(f"{run_id}  waiting     version 1  ")


@pytest.mark.usefixtures("sample_files")
@pytest.mark.parametrize(
    ("address", "status"),
    [
        ("http://127.0.0.1:8000", 200),
        ("http://localhost:8000", 200),
        ("http://website.example:8000", 400),
    ],
)
def test_a_website_cant_point_its_name_to_this_pc(address: str, status: int) -> None:
    """Otherwise it could read my data in my browser (DNS rebinding)."""
    app = create_app(replace(my_sources(), open_board=FakeBA().open))
    with TestClient(app, base_url=address) as browser:
        assert browser.get("/jobs").status_code == status


@pytest.mark.usefixtures("sample_files")
def test_no_website_may_read_an_answer() -> None:
    """Without this header, the browser doesn't give the answer to it (CORS)."""
    app = create_app(replace(my_sources(), open_board=FakeBA().open))
    with local_client(app) as browser:
        answer = browser.get("/jobs", headers={"Origin": "http://website.example"})
    assert "access-control-allow-origin" not in answer.headers


# The web app makes its types from the schema. So what isn't there doesn't exist for it.
@pytest.mark.parametrize(
    ("method", "path", "errors"),
    [
        ("get", "/setup", []),
        ("get", "/profile", ["409"]),
        ("put", "/profile", ["500"]),
        ("post", "/profile/cv", ["409"]),
        ("post", "/profile/draft", ["409", "502"]),
        ("get", "/contact", ["409"]),
        ("put", "/contact", ["409", "500"]),
        ("get", "/facts", ["409"]),
        ("post", "/facts", ["409", "500"]),
        ("put", "/facts/{fact_id}", ["404", "409", "500"]),
        ("delete", "/facts/{fact_id}", ["404", "409", "500"]),
        ("get", "/career", ["409"]),
        ("put", "/career", ["500"]),
        ("get", "/interview", []),
        ("post", "/interview", ["409", "500", "502"]),
        ("put", "/interview/topics/{topic_id}/answers", ["404", "409", "500"]),
        (
            "post",
            "/interview/topics/{topic_id}/sentences",
            ["404", "409", "500", "502"],
        ),
        ("get", "/jobs", []),
        ("post", "/jobs/search", ["409", "502"]),
        ("post", "/jobs/hidden", []),
        ("get", "/jobs/{ref}", ["404", "409", "502"]),
        ("post", "/letters", ["404", "409", "502"]),
        ("get", "/letters", []),
        ("get", "/letters/{run_id}", ["404"]),
        ("post", "/letters/{run_id}/decision", ["404", "409"]),
        ("post", "/letters/{run_id}/retry", ["404", "409"]),
        ("delete", "/letters/{run_id}", ["404"]),
        ("get", "/letters/{run_id}/file", ["404"]),
        ("get", "/letters/{run_id}/pages/{number}", ["404", "409"]),
    ],
)
def test_the_schema_names_each_error(method: str, path: str, errors: list[str]) -> None:
    """FastAPI adds the 422 itself."""
    route = create_app(my_sources()).openapi()["paths"][path][method]
    problem = {"schema": {"$ref": "#/components/schemas/Problem"}}
    named = [
        status
        for status, answer in route["responses"].items()
        # A deleted letter has no content, and a PDF is no JSON.
        if answer.get("content", {}).get("application/json") == problem
    ]
    assert sorted(named) == errors


@pytest.mark.parametrize(
    ("union", "kinds"),
    [
        (
            "State",
            ["exported", "failed", "queued", "review", "stopped", "writing"],
        ),
        (
            "Step",
            ["asks_once_more", "corrects", "no_answer", "no_schema", "not_corrected"],
        ),
    ],
)
def test_the_schema_tells_the_states_and_the_steps_apart(
    union: str, kinds: list[str]
) -> None:
    """Without a ``kind`` of its own, TypeScript couldn't say which one it is."""
    schemas = create_app(my_sources()).openapi()["components"]["schemas"]
    found: list[str] = []
    for member in schemas[union]["anyOf"]:
        kind = schemas[member["$ref"].rpartition("/")[2]]["properties"]["kind"]
        found += kind["enum"] if "enum" in kind else [kind["const"]]
    assert sorted(found) == kinds
