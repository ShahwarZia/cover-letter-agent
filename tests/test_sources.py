"""The demo, asked over HTTP as the web app does it."""

import time
from pathlib import Path

import pytest
from ba import local_client
from fastapi.testclient import TestClient

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.sources import demo_sources
from cover_letter_agent.paths import (
    letters_folder,
    me_file,
    profile_file,
    runs_db,
    signature_file,
)

REF = "10000-0000000001-S"


def _in_review(api: TestClient, run_id: str) -> tuple[int, str]:
    """Waits until the letter is ready. Returns its version and its text."""
    for _ in range(500):
        letter = api.get(f"/letters/{run_id}").json()
        if letter["state"]["kind"] == "review":
            assert letter["problems"] == []
            return letter["version"], letter["text"]
        time.sleep(0.01)
    raise AssertionError(f"the letter is still {letter['state']}")


@pytest.mark.usefixtures("demo_letters")
def test_the_demo_works_although_all_of_mine_is_broken(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A letter gets from the click to the PDF, and in the end nothing is left."""
    signature = signature_file().with_suffix(".jpg")
    mine = [profile_file(), me_file(), signature, runs_db(), Path(".env")]
    for file in mine:
        file.parent.mkdir(exist_ok=True)
        file.write_text("broken")
    monkeypatch.setattr("cover_letter_agent.api.board.JobsucheClient", None)
    monkeypatch.setattr("cover_letter_agent.demo.writer.PAUSE", 0.0)
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(temporary))

    app = create_app(demo_sources())
    # The server itself has to open its folder. If anything did it before, the folder
    # would stay after a kill, because then uvicorn ends the program at once.
    assert list(temporary.iterdir()) == []
    with local_client(app) as api:
        ready = {"demo": True, "profile": "ok", "me": "ok", "model": "ok"}
        assert api.get("/setup").json() == ready

        run_id = api.post("/letters", json={"ref": REF}).json()["run_id"]
        version, text = _in_review(api, run_id)
        assert "2021 bis 2026" in text  # corrected, the first letter says 2019

        decision = f"/letters/{run_id}/decision"
        comment = {"action": "send_back", "text": "Bitte kürzer."}
        api.post(decision, json={"version": version, **comment})
        version, text = _in_review(api, run_id)
        assert "2021" not in text

        done = api.post(decision, json={"version": version, "action": "approve"})
        assert done.json()["state"] == {"kind": "exported"}
        pdf = api.get(f"/letters/{run_id}/file")
        assert pdf.content.startswith(b"%PDF")

    assert list(temporary.iterdir()) == []
    assert {file.read_text() for file in mine} == {"broken"}
    assert not letters_folder().exists()
