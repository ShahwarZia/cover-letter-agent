"""The interview, asked over HTTP as the web app does it."""

import json
from collections.abc import Iterator
from dataclasses import replace
from typing import cast

import pytest
from ba import FakeBA, local_client
from fastapi.testclient import TestClient
from reader import JOB, STUDIES, FakeReader

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.errors import BusyError
from cover_letter_agent.api.interview import ModelAtWork
from cover_letter_agent.api.sources import my_sources
from cover_letter_agent.paths import career_file, interview_file, me_file, profile_file

pytestmark = pytest.mark.usefixtures("sample_files")

CAREER = {"stations": [JOB, STUDIES]}
QUESTION = "What was Rust for?"


@pytest.fixture
def reader() -> FakeReader:
    reader = FakeReader()
    reader.questions = {"stations": [{"station": 1, "questions": [QUESTION]}]}
    return reader


@pytest.fixture
def api(reader: FakeReader) -> Iterator[TestClient]:
    sources = replace(
        my_sources(), open_board=FakeBA().open, pick_reader=lambda: reader
    )
    with local_client(create_app(sources)) as client:
        yield client


def _detail(api: TestClient) -> tuple[int, str]:
    answer = api.post("/interview", json={})
    return answer.status_code, answer.json()["detail"]


def test_prepare_an_interview(api: TestClient, reader: FakeReader) -> None:
    assert api.get("/interview").json() == {"topics": []}
    api.put("/career", json=CAREER)
    answer = api.post("/interview", json={})
    assert answer.status_code == 200
    topics = cast(list[dict[str, object]], answer.json()["topics"])
    assert [QUESTION] in [
        [question["text"] for question in cast(list[dict[str, str]], t["questions"])]
        for t in topics
    ]
    assert api.get("/interview").json() == answer.json()
    # Nothing is new, so the model isn't asked again.
    assert api.post("/interview", json={}).json() == answer.json()
    assert len(reader.asked) == 1


def test_what_an_interview_needs_first(api: TestClient, reader: FakeReader) -> None:
    text = "there is no career yet, make one from your CV first"
    assert _detail(api) == (409, text)
    # A damaged one costs only this file.
    career_file().write_text("{")
    assert _detail(api) == (409, text)

    api.put("/career", json=CAREER)
    facts = me_file().read_text("utf-8")
    me_file().write_text("broken")
    assert _detail(api)[0] == 409
    me_file().write_text(facts, "utf-8")
    profile_file().unlink()
    assert _detail(api)[0] == 409
    assert reader.asked == []
    assert not interview_file().exists()


def test_a_new_user_has_no_facts_yet(api: TestClient) -> None:
    me_file().unlink()
    api.put("/career", json=CAREER)
    assert api.post("/interview", json={}).status_code == 200


def test_a_useless_answer_of_the_model(
    api: TestClient, reader: FakeReader, caplog: pytest.LogCaptureFixture
) -> None:
    api.put("/career", json=CAREER)
    good, reader.questions = reader.questions, {"stations": "Geheim"}
    detail = "the model gave no usable answer, the terminal says why"
    assert _detail(api) == (502, detail)
    assert "Geheim" not in caplog.text
    # The next click works.
    reader.questions = good
    assert api.post("/interview", json={}).status_code == 200


def test_another_website_cant_start_it(api: TestClient, reader: FakeReader) -> None:
    api.put("/career", json=CAREER)
    for headers in ({}, {"Content-Type": "text/plain"}):
        answer = api.post("/interview", content=json.dumps({}), headers=headers)
        assert answer.status_code == 422
    assert api.post("/interview").status_code == 422
    assert reader.asked == []


def test_a_second_click_costs_no_second_request() -> None:
    model_at_work = ModelAtWork()
    with model_at_work.on("questions"):
        with pytest.raises(BusyError), model_at_work.on("questions"):
            pytest.fail("the first one is still running")
        with model_at_work.on("another topic"):
            pass
    with pytest.raises(ValueError), model_at_work.on("questions"):
        raise ValueError
    with model_at_work.on("questions"):  # also after an error
        pass


def test_a_second_click_gets_a_409(api: TestClient, reader: FakeReader) -> None:
    api.put("/career", json=CAREER)
    seen: list[tuple[int, str]] = []
    model_at_work: ModelAtWork = cast(
        ModelAtWork,
        api.app.state.model_at_work,  # type: ignore[attr-defined]
    )
    with model_at_work.on("questions"):
        seen.append(_detail(api))
    assert seen == [(409, "the model is still working on this")]
    assert reader.asked == []
