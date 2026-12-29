"""What the web app asks first. ``test_sources.py`` asks the same in the demo."""

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from ba import FakeBA, local_client
from fastapi.testclient import TestClient

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.sources import my_sources
from cover_letter_agent.paths import me_file, profile_file


@pytest.fixture
def api() -> Iterator[TestClient]:
    app = create_app(replace(my_sources(), open_board=FakeBA().open))
    with local_client(app) as client:
        yield client


def test_without_my_files_everything_is_missing(
    api: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The web app gets only the words. The terminal says what to do."""
    assert api.get("/setup").json() == {
        "demo": False,
        "profile": "missing",
        "contact": "missing",
        "me": "missing",
        "model": "missing",
    }
    assert caplog.messages == [
        f"{profile_file()}: no profile yet, make one from your CV or save one with "
        "job-match-mcp first",
        f"{me_file()}: No such file or directory",
        "LLM_BASE_URL: Field required; LLM_MODEL: Field required; LLM_API_KEY: Field "
        f"required. Copy .env.example to {tmp_path / '.env'} and fill it in",
    ]


@pytest.mark.usefixtures("sample_files")
def test_a_mistake_in_my_files_counts_at_once(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    parts = ("profile", "contact", "me", "model")
    ready = {"demo": False} | dict.fromkeys(parts, "ok")
    assert api.get("/setup").json() == ready
    assert caplog.messages == []

    profile_file().write_text("broken")
    me_file().write_text("broken")
    monkeypatch.delenv("LLM_API_KEY")  # like a copy of .env.example
    broken = {"demo": False} | dict.fromkeys(parts, "broken")
    assert api.get("/setup").json() == broken
    assert [message.partition(": ")[0] for message in caplog.messages] == [
        str(profile_file()),
        str(me_file()),
        "LLM_API_KEY",
    ]
