"""The interview, asked over HTTP as the web app does it."""

import json
from collections.abc import Iterator
from dataclasses import replace
from typing import Any, cast  # Any: JSON answers, read field by field

import pytest
from ba import FakeBA, local_client
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response  # the answers of TestClient
from reader import JOB, STUDIES, FakeReader

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.errors import BusyError
from cover_letter_agent.api.interview import ModelAtWork
from cover_letter_agent.api.sources import my_sources
from cover_letter_agent.files import NotSavedError
from cover_letter_agent.inputs.me import load_facts
from cover_letter_agent.interview.answers import with_answers
from cover_letter_agent.interview.topics import load_interview, save_interview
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
    model_at_work: ModelAtWork = cast(FastAPI, api.app).state.model_at_work
    with model_at_work.on("questions"):
        assert _detail(api) == (409, "the model is still working on this")
    assert reader.asked == []


def _topic(api: TestClient) -> dict[str, Any]:
    """The one of the job."""
    api.put("/career", json=CAREER)
    topics = api.post("/interview", json={}).json()["topics"]
    topic: dict[str, Any] = next(t for t in topics if t["station"] == JOB)
    return topic


def _type(api: TestClient, topic_id: str, *answers: str) -> Response:
    url = f"/interview/topics/{topic_id}/answers"
    return api.put(url, json={"answers": answers})


def _write(api: TestClient, topic_id: str) -> Response:
    return api.post(f"/interview/topics/{topic_id}/sentences")


def _saved(api: TestClient, topic_id: str) -> dict[str, Any]:
    topics = api.get("/interview").json()["topics"]
    topic: dict[str, Any] = next(t for t in topics if t["id"] == topic_id)
    return topic


SENTENCES = {
    "facts": [
        {"text": "Ich habe Rust benutzt.", "answers": [1], "place": "x"},
        {"text": "Das war 50 % schneller.", "answers": [1], "place": "x"},
    ],
    "questions": ["Who used it?"],
}


def test_from_my_answers_to_sentences(api: TestClient, reader: FakeReader) -> None:
    topic_id = _topic(api)["id"]
    answer = _type(api, topic_id, "  for a fast import ")
    assert answer.status_code == 200
    assert answer.json()["questions"][0]["answer"] == "for a fast import"
    assert answer.json() == _saved(api, topic_id)
    assert len(reader.asked) == 1  # only for the questions

    reader.sentences = SENTENCES
    answer = _write(api, topic_id)
    assert answer.status_code == 200
    topic = answer.json()
    assert topic == _saved(api, topic_id)
    assert [
        (s["text"], s["questions"], [m["words"] for m in s["marks"]])
        for s in topic["sentences"]
    ] == [
        ("Ich habe Rust benutzt.", [1], []),
        ("Das war 50 % schneller.", [1], ["50"]),
    ]
    assert [q["text"] for q in topic["questions"]] == [QUESTION, "Who used it?"]

    # A new CV keeps all of it.
    api.post("/interview", json={})
    assert _saved(api, topic_id) == topic
    # The page of before knows only one question.
    answer = _type(api, topic_id, "other")
    assert (answer.status_code, answer.json()) == (
        409,
        {"detail": "this topic has other questions now, load it again"},
    )


def test_what_the_sentences_need(api: TestClient, reader: FakeReader) -> None:
    topic_id = _topic(api)["id"]
    answer = _write(api, topic_id)
    assert (answer.status_code, answer.json()) == (
        409,
        {"detail": "answer at least one question of this topic first"},
    )
    for unknown in (_write(api, "x"), _type(api, "x", "y")):
        assert (unknown.status_code, unknown.json()) == (
            404,
            {"detail": "there is no such topic any more, load the interview again"},
        )
    assert _type(api, topic_id, "x" * 2001).status_code == 422
    assert _type(api, topic_id, "x" * 2000).status_code == 200
    model_at_work: ModelAtWork = cast(FastAPI, api.app).state.model_at_work
    with model_at_work.on(topic_id):
        assert _write(api, topic_id).status_code == 409
    assert len(reader.asked) == 1


def test_my_contact_details_never_go_to_a_model(
    api: TestClient, reader: FakeReader
) -> None:
    topic_id = _topic(api)["id"]
    old = api.get("/contact").json()
    refused = _type(api, topic_id, f"call me: {old['phone']}")
    detail = (
        "your answer holds your contact details (phone), and they must not go to a "
        "model. Take them out first"
    )
    assert (refused.status_code, refused.json()) == (409, {"detail": detail})
    assert _saved(api, topic_id)["questions"][0]["answer"] == ""

    # They can become my contact details after I have typed them.
    _type(api, topic_id, "at 030 9955123")
    api.put("/contact", json=old | {"phone": "030 9955123"})
    assert _write(api, topic_id).status_code == 409
    assert len(reader.asked) == 1

    # Without a me.toml, nobody knows them.
    me_file().unlink()
    assert _write(api, topic_id).status_code == 200


def test_a_failed_request_loses_nothing(
    api: TestClient, reader: FakeReader, caplog: pytest.LogCaptureFixture
) -> None:
    topic_id = _topic(api)["id"]
    before = _type(api, topic_id, "Vertraulich").json()
    reader.sentences = {"facts": "Geheim"}
    assert _write(api, topic_id).status_code == 502
    assert _saved(api, topic_id) == before
    assert "Vertraulich" not in caplog.text
    assert "Geheim" not in caplog.text


def test_an_answer_that_i_change_meanwhile(api: TestClient, reader: FakeReader) -> None:
    topic_id = _topic(api)["id"]
    _type(api, topic_id, "for a fast import")
    reader.sentences = SENTENCES

    def change() -> None:
        interview = load_interview(interview_file())
        new = with_answers(interview.topic(topic_id), ["for a game"])
        save_interview(interview.replace(new), interview_file())

    reader.meanwhile = change
    topic = _write(api, topic_id).json()
    assert topic["questions"][0]["answer"] == "for a game"
    assert topic["sentences"] == []


WORK = {"kind": "work", "employer": "Muster Web GmbH"}


def _approve(api: TestClient, topic_id: str, *facts: dict[str, object]) -> Response:
    return api.post(f"/interview/topics/{topic_id}/approve", json={"facts": facts})


def _skip(api: TestClient, topic_id: str, skipped: bool) -> Response:
    url = f"/interview/topics/{topic_id}/skip"
    return api.post(url, json={"skipped": skipped})


def _with_sentences(api: TestClient, reader: FakeReader) -> str:
    """The ID of a topic whose sentences I can approve."""
    topic_id: str = _topic(api)["id"]
    _type(api, topic_id, "Vertraulich")
    reader.sentences = SENTENCES
    _write(api, topic_id)
    return topic_id


DONE = {"detail": "this topic is done, bring it back to add something"}


def test_from_sentences_to_facts(api: TestClient, reader: FakeReader) -> None:
    topic_id = _with_sentences(api, reader)
    before = load_facts(me_file()).texts
    highest = max(int(fact_id[1:]) for fact_id in before)
    ids = [f"F{highest + 1}", f"F{highest + 2}"]
    facts: list[dict[str, object]] = [
        {"text": " Ich habe Rust\nbenutzt. ", "place": WORK},
        {"text": "Ich lerne gern.", "place": {"kind": "about_me"}},
    ]
    answer = _approve(api, topic_id, *facts)
    assert (answer.status_code, answer.json()) == (200, {"ids": ids})
    texts, places = load_facts(me_file())
    assert texts == before | dict(
        zip(ids, ["Ich habe Rust benutzt.", "Ich lerne gern."], strict=True)
    )
    assert places[ids[0]].employer == "Muster Web GmbH"
    assert places[ids[1]].kind == "about_me"

    # Only the facts stay, not even the question that the model has asked back.
    topic = _saved(api, topic_id)
    assert (topic["state"], topic["sentences"]) == ("done", [])
    assert [(q["text"], q["answer"]) for q in topic["questions"]] == [(QUESTION, "")]
    assert "Vertraulich" not in interview_file().read_text("utf-8")

    # A second click, and an old tab that still has my answer.
    for again in (_approve(api, topic_id, *facts), _type(api, topic_id, "x")):
        assert (again.status_code, again.json()) == (409, DONE)
    assert _write(api, topic_id).status_code == 409
    assert load_facts(me_file()).texts == texts


def test_done_without_a_fact(api: TestClient) -> None:
    topic_id = _topic(api)["id"]
    me_file().unlink()  # not even this is needed
    assert _approve(api, topic_id).json() == {"ids": []}
    assert _saved(api, topic_id)["state"] == "done"
    assert not me_file().exists()


def test_a_crash_between_the_two_files_writes_nothing_twice(
    api: TestClient, reader: FakeReader, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The facts are saved and my answers are still there. So I click again."""
    topic_id = _with_sentences(api, reader)
    fact: dict[str, object] = {"text": "Ich habe Rust benutzt.", "place": WORK}

    def full(*_: object) -> None:
        raise NotSavedError("your interview", "the disk is full")

    with monkeypatch.context() as patched:
        patched.setattr("cover_letter_agent.api.interview.save_interview", full)
        assert _approve(api, topic_id, fact).status_code == 500
    texts = load_facts(me_file()).texts
    [written] = [i for i, text in texts.items() if text == "Ich habe Rust benutzt."]
    assert _saved(api, topic_id)["state"] == "open"

    assert _approve(api, topic_id, fact).json() == {"ids": [written]}
    assert load_facts(me_file()).texts == texts
    assert _saved(api, topic_id)["state"] == "done"


@pytest.mark.parametrize(
    "fact",
    [
        {"text": " ", "place": WORK},
        {"text": "x" * 401, "place": WORK},
        {"text": "Geheim", "place": {"kind": "work"}},
        {"text": "Geheim", "place": {"kind": "education", "employer": "Geheim"}},
    ],
)
def test_what_cant_be_a_fact(api: TestClient, fact: dict[str, object]) -> None:
    topic_id = _topic(api)["id"]
    before = me_file().read_bytes()
    answer = _approve(api, topic_id, fact)
    assert answer.status_code == 422
    assert "Geheim" not in answer.text
    assert me_file().read_bytes() == before
    assert _saved(api, topic_id)["state"] == "open"


def test_why_an_approval_is_not_possible(api: TestClient, reader: FakeReader) -> None:
    topic_id = _with_sentences(api, reader)
    fact: dict[str, object] = {"text": "Ich habe Rust benutzt.", "place": WORK}
    assert _approve(api, "x", fact).status_code == 404

    model_at_work: ModelAtWork = cast(FastAPI, api.app).state.model_at_work
    with model_at_work.on(topic_id):
        assert _approve(api, topic_id, fact).status_code == 409

    phone = api.get("/contact").json()["phone"]
    refused = _approve(api, topic_id, fact | {"text": f"Ruf an: {phone}"})
    assert refused.status_code == 409
    assert refused.json()["detail"].startswith("your sentence holds your contact")

    many = [fact | {"text": f"Ich habe {number} Apps gebaut."} for number in range(60)]
    refused = _approve(api, topic_id, *many)
    assert (refused.status_code, refused.json()) == (
        409,
        {
            "detail": "there is room for 60 facts. Approve fewer, or delete old ones "
            "in your me.toml"
        },
    )

    me_file().unlink()
    assert _approve(api, topic_id, fact).json() == {
        "detail": "there are no contact details yet, save them first"
    }
    # After all of this, nothing is lost.
    assert _saved(api, topic_id)["questions"][0]["answer"] == "Vertraulich"


def test_skip_a_topic_and_bring_it_back(api: TestClient) -> None:
    topic_id = _topic(api)["id"]
    before = _type(api, topic_id, "for a fast import").json()
    skipped = _skip(api, topic_id, True)
    assert skipped.json() == before | {"state": "skipped"}
    assert skipped.json() == _saved(api, topic_id)
    assert _skip(api, topic_id, False).json() == before
    assert _skip(api, "x", True).status_code == 404


def test_bring_back_what_is_done(api: TestClient) -> None:
    """Then I can add something. My old answers are gone."""
    topic_id = _topic(api)["id"]
    _type(api, topic_id, "for a fast import")
    _approve(api, topic_id)
    refused = _skip(api, topic_id, True)
    assert (refused.status_code, refused.json()) == (409, DONE)
    topic = _skip(api, topic_id, False).json()
    assert topic["state"] == "open"
    assert topic["questions"][0]["answer"] == ""
    assert _type(api, topic_id, "for a game").status_code == 200


@pytest.mark.parametrize("action", ["approve", "skip"])
def test_another_website_cant_change_a_topic(api: TestClient, action: str) -> None:
    topic_id = _topic(api)["id"]
    body = json.dumps({"facts": [], "skipped": True})
    url = f"/interview/topics/{topic_id}/{action}"
    answer = api.post(url, content=body, headers={"Content-Type": "text/plain"})
    assert answer.status_code == 422
    assert _saved(api, topic_id)["state"] == "open"
