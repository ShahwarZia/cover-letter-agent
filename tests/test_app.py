from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from ba import FakeBA, local_client
from fastapi.testclient import TestClient
from job_match_agent.board import JobBoard
from jobsuche_client import JobsucheClient

from cover_letter_agent.api.app import create_app
from cover_letter_agent.inputs.load import SAMPLES, load_sample
from cover_letter_agent.paths import profile_file


def test_one_job_board_is_open_as_long_as_the_server_runs() -> None:
    log: list[str] = []

    @asynccontextmanager
    async def open_board() -> AsyncIterator[JobBoard]:
        log.append("opened")
        async with FakeBA().open() as client:
            yield client
        log.append("closed")

    with local_client(create_app(open_board, lambda: load_sample().profile)) as api:
        for _ in range(2):
            assert api.get("/jobs").status_code == 200
        assert log == ["opened"]
    assert log == ["opened", "closed"]


def test_by_default_it_asks_the_ba_with_my_saved_profile(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The profile is read at each request, and never changed."""

    def client(*, timeout: float, max_retries: int) -> JobsucheClient:
        assert (timeout, max_retries) == (10.0, 1)
        return FakeBA().open()

    monkeypatch.setattr("cover_letter_agent.api.board.JobsucheClient", client)
    file = profile_file()
    with local_client(create_app()) as api:
        missing = api.get("/jobs")

        file.parent.mkdir()
        (SAMPLES / "profile.json").copy(file)
        saved = file.read_bytes()
        assert api.get("/jobs?where=Ulm").json()["search"]["where"] == "Ulm"
        assert api.get("/jobs").json()["search"]["where"] == "Berlin"
        assert file.read_bytes() == saved

        file.write_bytes(saved.replace(b'"radius_km": 25', b'"radius_km": 250'))
        damaged = api.get("/jobs")

    for answer in (missing, damaged):
        assert answer.status_code == 409
        assert answer.json() == {
            "detail": "there is no profile that can be used, save one with "
            "job-match-mcp"
        }
    # Only the terminal says what is wrong.
    assert caplog.messages == [
        f"{file}: no profile yet, save one with job-match-mcp first",
        f"{file}: radius_km: Input should be less than or equal to 100",
    ]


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
    app = create_app(FakeBA().open, lambda: load_sample().profile)
    with TestClient(app, base_url=address) as browser:
        assert browser.get("/jobs").status_code == status


def test_no_website_may_read_an_answer() -> None:
    """Without this header, the browser doesn't give the answer to it (CORS)."""
    app = create_app(FakeBA().open, lambda: load_sample().profile)
    with local_client(app) as browser:
        answer = browser.get("/jobs", headers={"Origin": "http://website.example"})
    assert "access-control-allow-origin" not in answer.headers
