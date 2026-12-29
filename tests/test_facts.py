"""My facts, asked over HTTP as the web app does it. ``test_letters.py`` has a letter
whose fact I change or delete."""

import asyncio
import json
from collections.abc import Iterator
from dataclasses import replace

import httpx
import pytest
from ba import FakeBA, local_client
from fastapi.testclient import TestClient

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.sources import demo_sources, my_sources
from cover_letter_agent.demo.files import ME_FILE
from cover_letter_agent.inputs.me import load_facts
from cover_letter_agent.paths import me_file

WORK = {"kind": "work", "employer": "Muster Web GmbH"}
STUDIES = {"kind": "education", "employer": ""}
NEW: dict[str, object] = {"text": "Ich habe Rust benutzt.", "place": WORK}
GONE = {"detail": "there is no such fact any more, load your facts again"}


@pytest.fixture
def api() -> Iterator[TestClient]:
    sources = replace(my_sources(), open_board=FakeBA().open)
    with local_client(create_app(sources)) as client:
        yield client


@pytest.mark.usefixtures("sample_files")
def test_list_add_change_and_delete(api: TestClient) -> None:
    before = api.get("/facts").json()
    assert [fact["id"] for fact in before] == ["F1", "F2", "F3", "F4", "F5"]
    assert before[3] == {
        "id": "F4",
        "text": "Ich habe einen Bachelor in Medieninformatik.",
        "place": STUDIES,
    }

    added = api.post("/facts", json=NEW | {"text": " Ich habe Rust\nbenutzt. "})
    assert (added.status_code, added.json()) == (200, {"id": "F6", **NEW})
    # A second click.
    assert api.post("/facts", json=NEW).json() == added.json()
    assert len(api.get("/facts").json()) == 6

    corrected = {"text": "Ich habe Rust gelernt.", "place": {"kind": "education"}}
    changed = api.put("/facts/F6", json=corrected)
    assert changed.status_code == 200
    assert changed.json() == {"id": "F6", **corrected, "place": STUDIES}
    assert changed.json() in api.get("/facts").json()

    deleted = api.delete("/facts/F6")
    assert (deleted.status_code, deleted.content) == (204, b"")
    assert api.get("/facts").json() == before
    assert api.post("/facts", json=NEW).json()["id"] == "F7"


@pytest.mark.usefixtures("sample_files")
def test_the_list_has_the_order_of_the_file(api: TestClient) -> None:
    """After an interview, the facts about me can stand first."""
    contact, _ = me_file().read_text("utf-8").split("# Each fact")
    facts = "[facts.about_me]\nF2 = 'b'\nF1 = 'a'\n[facts.work.'X ']\nF3 = 'c'\n"
    me_file().write_text(f"{contact}{facts}", "utf-8")
    assert [fact["id"] for fact in api.get("/facts").json()] == ["F2", "F1", "F3"]


def test_a_new_user_types_the_first_fact(api: TestClient) -> None:
    assert api.get("/facts").json() == []
    assert api.delete("/facts/F1").status_code == 404
    refused = api.post("/facts", json=NEW)
    assert (refused.status_code, refused.json()) == (
        409,
        {"detail": "there are no contact details yet, save them first"},
    )
    contact = dict.fromkeys(("name", "street", "city", "email", "phone"), "Erika")
    api.put("/contact", json=contact)
    assert api.get("/facts").json() == []
    assert api.post("/facts", json=NEW).json()["id"] == "F1"
    assert api.get("/setup").json()["me"] == "ok"

    # Without my last fact, the file is not damaged.
    api.delete("/facts/F1")
    assert api.get("/facts").json() == []
    assert api.get("/setup").json()["me"] == "missing"


@pytest.mark.usefixtures("sample_files")
def test_an_unknown_fact(api: TestClient) -> None:
    """Another tab has deleted it."""
    before = me_file().read_bytes()
    for answer in (api.put("/facts/F9", json=NEW), api.delete("/facts/F9")):
        assert (answer.status_code, answer.json()) == (404, GONE)
    assert me_file().read_bytes() == before


@pytest.mark.usefixtures("sample_files")
@pytest.mark.parametrize(
    ("fact", "status"),
    [
        ({"text": " ", "place": WORK}, 422),
        ({"text": "Geheim" * 70, "place": WORK}, 422),
        ({"text": "Geheim", "place": {"kind": "work"}}, 422),
        ({"text": "Geheim", "place": {"kind": "education", "employer": "Geheim"}}, 422),
        ({"text": "Geheim: 030 23125001", "place": WORK}, 409),
    ],
)
def test_what_cant_be_a_fact(
    api: TestClient,
    fact: dict[str, object],
    status: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    before = me_file().read_bytes()
    for answer in (api.post("/facts", json=fact), api.put("/facts/F1", json=fact)):
        assert answer.status_code == status
        assert "Geheim" not in answer.text + caplog.text
        assert "23125001" not in answer.text + caplog.text
    assert me_file().read_bytes() == before


@pytest.mark.usefixtures("sample_files")
def test_only_the_terminal_says_what_is_wrong_in_the_file(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    text = me_file().read_text("utf-8").replace("F4 =", "Geheim =")
    me_file().write_text(text, "utf-8")
    answers = [
        api.get("/facts"),
        api.post("/facts", json=NEW),
        api.put("/facts/F1", json=NEW),
        api.delete("/facts/F1"),
    ]
    for answer in answers:
        assert (answer.status_code, answer.json()) == (
            409,
            {"detail": "your me.toml can't be used, the terminal says why"},
        )
    assert len(caplog.messages) == 4
    # Neither a text nor the name of an employer.
    assert "Bachelor" not in caplog.text
    assert "Muster Web" not in caplog.text
    assert me_file().read_text("utf-8") == text


@pytest.mark.usefixtures("sample_files")
def test_another_website_cant_change_my_facts(api: TestClient) -> None:
    """Without asking, a browser only sends a text or a form for it. Before a PUT or a
    DELETE it asks the API, and gets no permission."""
    before = me_file().read_bytes()
    plain = {"Content-Type": "text/plain"}
    answer = api.post("/facts", content=json.dumps(NEW), headers=plain)
    assert answer.status_code == 422
    for method in ("PUT", "DELETE"):
        headers = {
            "Origin": "http://website.example",
            "Access-Control-Request-Method": method,
        }
        asked = api.options("/facts/F1", headers=headers)
        assert asked.status_code == 405
        assert "access-control-allow-origin" not in asked.headers
    assert me_file().read_bytes() == before


@pytest.mark.anyio
@pytest.mark.usefixtures("sample_files")
async def test_many_changes_at_the_same_time_lose_nothing() -> None:
    """Each one reads the whole file and writes it again."""
    app = create_app(replace(my_sources(), open_board=FakeBA().open))
    transport = httpx.ASGITransport(app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://localhost") as api,
    ):
        texts = [f"Ich habe {number} Apps gebaut." for number in range(10)]
        answers = await asyncio.gather(
            api.delete("/facts/F1"),
            api.put("/facts/F2", json=NEW),
            *(api.post("/facts", json=NEW | {"text": text}) for text in texts),
        )
    assert [answer.status_code for answer in answers] == [204, *[200] * 11]
    saved = load_facts(me_file()).texts
    assert "F1" not in saved
    assert saved["F2"] == NEW["text"]
    assert set(texts) <= set(saved.values())
    assert len(saved) == 14


@pytest.mark.usefixtures("demo_letters")
def test_the_demo_changes_only_its_copy() -> None:
    before = ME_FILE.read_bytes()
    with local_client(create_app(demo_sources())) as api:
        assert api.put("/facts/F1", json=NEW).status_code == 200
        assert api.delete("/facts/F12").status_code == 204
        assert api.post("/facts", json=NEW | {"text": "Neu."}).json()["id"] == "F13"
        assert len(api.get("/facts").json()) == 12
    assert ME_FILE.read_bytes() == before
    assert not me_file().exists()
