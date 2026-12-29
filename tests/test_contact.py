"""My contact details, asked over HTTP as the web app does it."""

from collections.abc import Iterator
from dataclasses import replace

import pytest
from ba import REF, FakeBA, local_client
from fastapi.testclient import TestClient

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.sources import demo_sources, my_sources
from cover_letter_agent.demo.files import ME_FILE
from cover_letter_agent.paths import me_file

ERIKA = {
    "name": "Erika Mustermann",
    "street": "Musterweg 12",
    "city": "10115 Berlin",
    "email": "erika.mustermann@example.com",
    "phone": "030 23125042",
}


@pytest.fixture
def api() -> Iterator[TestClient]:
    with local_client(
        create_app(replace(my_sources(), open_board=FakeBA().open))
    ) as client:
        yield client


def _states(api: TestClient) -> tuple[str, str]:
    setup = api.get("/setup").json()
    return setup["contact"], setup["me"]


def test_a_new_user_needs_no_editor(api: TestClient) -> None:
    missing = api.get("/contact")
    assert missing.status_code == 409
    assert missing.json() == {
        "detail": "there are no contact details yet, save them first"
    }
    assert _states(api) == ("missing", "missing")

    answer = api.put("/contact", json=ERIKA)
    assert (answer.status_code, answer.json()) == (200, ERIKA)
    assert api.get("/contact").json() == ERIKA
    # A file without facts isn't damaged.
    assert _states(api) == ("ok", "missing")

    # It counts at once: nobody has to say the name again.
    pieces = api.post("/profile/cv", files={"cv": ("cv.md", b"Erika, Vue 3")}).json()
    assert [piece["text"] for piece in pieces if piece["hidden"]] == ["Erika"]


@pytest.mark.usefixtures("sample_files")
def test_a_letter_still_needs_a_fact(api: TestClient) -> None:
    me_file().unlink()
    api.put("/contact", json=ERIKA)
    answer = api.post("/letters", json={"ref": REF})
    assert answer.status_code == 409
    assert answer.json() == {
        "detail": "there are no facts yet, and a letter needs at least one"
    }


@pytest.mark.usefixtures("sample_files")
def test_my_facts_stay(api: TestClient) -> None:
    before = me_file().read_text("utf-8")
    old = api.get("/contact").json()
    assert api.put("/contact", json=old | {"phone": "030 99"}).status_code == 200
    assert me_file().read_text("utf-8") == before.replace(old["phone"], "030 99")
    assert _states(api) == ("ok", "ok")


@pytest.mark.usefixtures("sample_files")
def test_a_mistake_in_a_fact_is_not_mine_to_replace(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    text = me_file().read_text("utf-8").replace("F1 =", "Geheim =")
    me_file().write_text(text, "utf-8")
    assert _states(api) == ("ok", "broken")
    caplog.clear()
    answer = api.put("/contact", json=ERIKA)
    assert answer.status_code == 409
    assert answer.json() == {
        "detail": "your me.toml can't be used, the terminal says why"
    }
    [message] = caplog.messages
    assert message.startswith(f"{me_file()}: facts.")  # and not the name of a new file
    assert me_file().read_text("utf-8") == text


def test_a_wrong_value_is_not_repeated_in_the_error(api: TestClient) -> None:
    answer = api.put("/contact", json=ERIKA | {"name": "Geheim" * 20, "phone": " "})
    assert answer.status_code == 422
    assert [error["loc"] for error in answer.json()["detail"]] == [
        ["body", "name"],
        ["body", "phone"],
    ]
    assert "Geheim" not in answer.text
    assert not me_file().exists()


@pytest.mark.usefixtures("demo_letters")
def test_the_demo_writes_into_a_copy() -> None:
    before = ME_FILE.read_bytes()
    with local_client(create_app(demo_sources())) as api:
        assert api.get("/contact").json() == ERIKA
        changed = ERIKA | {"name": "Erika Beispiel"}
        assert api.put("/contact", json=changed).status_code == 200
        assert api.get("/contact").json() == changed
    assert ME_FILE.read_bytes() == before
    assert not me_file().exists()
