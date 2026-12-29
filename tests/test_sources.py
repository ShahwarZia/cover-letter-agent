"""The demo, asked over HTTP as the web app does it."""

import time
from io import BytesIO
from pathlib import Path

import pytest
from ba import local_client
from fastapi.testclient import TestClient
from pypdf import PdfReader

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.sources import demo_sources
from cover_letter_agent.demo.board import DemoBoard
from cover_letter_agent.paths import (
    career_file,
    found_jobs_file,
    interview_file,
    known_jobs_file,
    letters_folder,
    me_file,
    profile_file,
    runs_db,
    signature_file,
)

REFS = DemoBoard().refs


@pytest.fixture(autouse=True)
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("cover_letter_agent.demo.writer.PAUSE", 0.0)


def _in_review(api: TestClient, run_id: str) -> tuple[str, str]:
    """Waits until the letter is ready. Returns its etag and its text."""
    for _ in range(500):
        letter = api.get(f"/letters/{run_id}").json()
        if letter["state"]["kind"] == "review":
            assert (letter["problems"], letter["pages"]) == ([], 1)
            return letter["etag"], letter["text"]
        time.sleep(0.01)
    raise AssertionError(f"the letter is still {letter['state']}")


def _from_the_click_to_the_pdf(api: TestClient, ref: str) -> tuple[str, str]:
    """Sends the letter back once, then approves it. Returns the text of both."""
    run_id = api.post("/letters", json={"ref": ref}).json()["run_id"]
    etag, first = _in_review(api, run_id)

    decision = f"/letters/{run_id}/decision"
    comment = {"action": "send_back", "text": "Bitte kürzer."}
    api.post(decision, json={"etag": etag, **comment})
    etag, shorter = _in_review(api, run_id)

    done = api.post(decision, json={"etag": etag, "action": "approve"})
    assert done.json()["state"] == {"kind": "exported"}
    assert api.get(f"/letters/{run_id}/file").content.startswith(b"%PDF")
    return first, shorter


@pytest.mark.parametrize("ref", REFS)
def test_the_recorded_letters_have_no_problem(ref: str) -> None:
    """The real ones. If a rule of the check changes, this says which ones it hits."""
    with local_client(create_app(demo_sources())) as api:
        first, shorter = _from_the_click_to_the_pdf(api, ref)
    assert len(shorter) < len(first)


@pytest.mark.usefixtures("demo_letters")
def test_an_approved_letter_of_the_demo_has_her_signature() -> None:
    with local_client(create_app(demo_sources())) as api:
        _from_the_click_to_the_pdf(api, REFS[0])
        [letter] = api.get("/letters").json()
        file = api.get(f"/letters/{letter['run_id']}/file").content
    assert len(PdfReader(BytesIO(file)).pages[0].images) == 1


@pytest.mark.usefixtures("demo_letters")
def test_the_demo_works_although_all_of_mine_is_broken(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A letter gets from the click to the PDF, and in the end nothing is left."""
    signature = signature_file().with_suffix(".jpg")
    mine = [profile_file(), me_file(), signature, runs_db(), found_jobs_file()]
    mine += [known_jobs_file(), career_file(), interview_file(), Path(".env")]
    for file in mine:
        file.parent.mkdir(exist_ok=True)
        file.write_text("broken")
    monkeypatch.setattr("cover_letter_agent.api.board.JobsucheClient", None)
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(temporary))

    app = create_app(demo_sources())
    # The server itself has to open its folder. If anything did it before, the folder
    # would stay after a kill, because then uvicorn ends the program at once.
    assert list(temporary.iterdir()) == []
    with local_client(app) as api:
        parts = ("profile", "contact", "me", "model")
        ready = {"demo": True} | dict.fromkeys(parts, "ok")
        assert api.get("/setup").json() == ready
        assert api.get("/career").json()["stations"][0]["time"] == "03/2021 – 06/2026"
        assert api.get("/interview").json()["topics"]
        assert api.get("/jobs").json()["jobs"] == []
        found = api.post("/jobs/search", json={}).json()
        assert [job["ref"] for job in found["jobs"]][0] == REFS[0]
        assert api.get("/jobs").json() == found
        hidden = api.post("/jobs/hidden", json={"ref": REFS[0], "hidden": True})
        assert hidden.json()["jobs"][0]["is_hidden"]
        first, shorter = _from_the_click_to_the_pdf(api, REFS[0])
    assert "2021 bis 2026" in first  # corrected, the model wrote 2019
    assert "2021" not in shorter

    assert list(temporary.iterdir()) == []
    assert {file.read_text() for file in mine} == {"broken"}
    assert not letters_folder().exists()
