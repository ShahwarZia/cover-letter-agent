"""The interview of the demo: one click for each topic, and no model behind it."""

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any  # JSON answers, read field by field

import pytest
from ba import local_client
from fastapi.testclient import TestClient
from job_match_agent.profile import Profile

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.sources import demo_sources
from cover_letter_agent.demo.files import (
    CAREER_FILE,
    INTERVIEW_FILE,
    ME_FILE,
    PROFILE_FILE,
)
from cover_letter_agent.demo.reader import RecordedReader
from cover_letter_agent.demo.runs import open_demo_files
from cover_letter_agent.inputs.me import load_facts
from cover_letter_agent.interview.career import load_career
from cover_letter_agent.interview.prepare import Known, prepare
from cover_letter_agent.interview.topics import load_interview

FILES = [CAREER_FILE, INTERVIEW_FILE, ME_FILE, PROFILE_FILE]


@pytest.fixture
def api(demo_letters: Path) -> Iterator[TestClient]:
    with local_client(create_app(demo_sources())) as client:
        yield client


def _topics(api: TestClient) -> list[dict[str, Any]]:
    topics: list[dict[str, Any]] = api.get("/interview").json()["topics"]
    return topics


@pytest.mark.anyio
async def test_her_interview_is_the_one_that_the_code_would_make() -> None:
    """The same stations, the same gap, the same skills and the same order.

    Her last job has an end, so this stays the same on every later day.
    """

    def nobody() -> RecordedReader:
        pytest.fail("a station has changed, so it would ask the model")

    async with open_demo_files() as files:
        career = load_career(files.career)
        assert career is not None
        skills = Profile.model_validate_json(files.profile.read_bytes()).skills
        known = Known(career, skills, load_facts(files.me))
        before = load_interview(files.interview)
        for today in (date(2026, 12, 29), date(2031, 1, 1)):
            assert await prepare(nobody, known, files.interview, today) == before


def test_from_her_answers_to_facts(api: TestClient) -> None:
    originals = [file.read_bytes() for file in FILES]
    ids: list[str] = []
    marks: list[str] = []
    for topic in _topics(api):
        assert all(question["answer"] for question in topic["questions"])
        url = f"/interview/topics/{topic['id']}"
        written = api.post(f"{url}/sentences").json()
        assert written["sentences"]
        for sentence in written["sentences"]:
            assert sentence["questions"]
            marks += [mark["reason"] for mark in sentence["marks"]]
        true = [
            {"text": sentence["text"], "place": sentence["place"]}
            for sentence in written["sentences"]
            if not sentence["marks"]
        ]
        ids += api.post(f"{url}/approve", json={"facts": true}).json()["ids"]
    # Exactly one, so it is easy to see what a mark is for.
    assert marks == ["30 is not in your answers"]
    assert ids == [f"F{number}" for number in range(13, 13 + len(ids))]
    assert {topic["state"] for topic in _topics(api)} == {"done"}
    assert [file.read_bytes() for file in FILES] == originals


def test_a_fact_never_names_her_illness(api: TestClient) -> None:
    [gap] = [topic for topic in _topics(api) if topic["kind"] == "gap"]
    assert "ill" in gap["questions"][0]["answer"].split()
    written = api.post(f"/interview/topics/{gap['id']}/sentences").json()
    assert "krank" not in json.dumps(written["sentences"])


def test_each_demo_has_other_ids(api: TestClient, demo_letters: Path) -> None:
    """So no website can guess them."""
    with local_client(create_app(demo_sources())) as other:
        ids = [topic["id"] for topic in [*_topics(api), *_topics(other)]]
    assert len({*ids}) == len(ids)


def test_a_station_that_i_add_in_the_demo(api: TestClient) -> None:
    """It gets a question too. But no sentences, because nothing is recorded for it."""
    career = api.get("/career").json()
    career["stations"].append({"kind": "own_project", "title": "Wetterstation"})
    api.put("/career", json=career)
    topics = api.post("/interview", json={}).json()["topics"]
    [new] = [t for t in topics if (t["station"] or {}).get("title") == "Wetterstation"]
    question = "What was it for, and what did you do yourself?"
    assert [q["text"] for q in new["questions"]] == [question]
    url = f"/interview/topics/{new['id']}"
    api.put(f"{url}/answers", json={"answers": ["it measures the rain"]})
    assert api.post(f"{url}/sentences").json()["sentences"] == []


def test_her_cv_gives_her_career_again(api: TestClient) -> None:
    text = CAREER_FILE.read_text("utf-8")
    draft = api.post("/profile/draft", json={"text": text}).json()["career"]
    assert draft["career"] == api.get("/career").json()
    assert (draft["new"], draft["gone"], draft["left_out"]) == ([], [], [])
    # Another CV: the code drops what doesn't stand there.
    app = json.loads(text)["stations"][3]
    short = "\n".join([app["title"], *app["lines"]])
    draft = api.post("/profile/draft", json={"text": short}).json()["career"]
    assert [station["title"] for station in draft["gone"]] == [
        "Softwareentwicklerin",
        "B.Sc. Medieninformatik",
        "Rechnungsleser",
    ]
