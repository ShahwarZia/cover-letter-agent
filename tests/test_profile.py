"""The profile from a CV, asked over HTTP as the web app does it."""

import json
from collections.abc import Iterator, Sequence
from dataclasses import replace
from functools import partial
from io import BytesIO
from pathlib import Path

import httpx
import pytest
import typst
from ba import FakeBA, local_client
from fastapi.testclient import TestClient
from httpx2 import Response  # the answers of TestClient
from job_match_agent.cv import MAX_CV_BYTES
from job_match_agent.llm.chat import (
    AssistantMessage,
    ChatResult,
    JsonObject,
    Message,
    ToolSpec,
)
from pypdf import PdfWriter

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.sources import demo_sources, my_sources
from cover_letter_agent.demo.files import PROFILE_FILE
from cover_letter_agent.llm.client import OpenAIChat
from cover_letter_agent.paths import me_file, profile_file

# The person of the sample.
CV = "Mara Beispiel 🎨\n030 23125001\n\nVue 3, TypeScript"
PIECES = [
    {"text": "Mara", "hidden": True},
    {"text": " ", "hidden": False},
    {"text": "Beispiel", "hidden": True},
    {"text": " 🎨\n", "hidden": False},
    {"text": "030 23125001", "hidden": True},
    {"text": "\n\nVue 3, TypeScript", "hidden": False},
]


class FakeReader:
    """A model that has read the CV. Change ``answer`` to get another profile."""

    def __init__(self) -> None:
        self.answer: dict[str, object] = {
            "search_terms": ["Webentwickler"],
            "city": "Hamburg",  # of the employer
            "skills": ["Vue 3", "Rust", "Docker"],
            "roles": [
                {"title": "Softwareentwicklerin", "start_year": 2022, "end_year": 2026}
            ],
            "education": [],
            "languages": [{"language": "Englisch", "level": "C2"}],
        }
        self.asked: list[str] = []  # all that each request has told the model

    async def chat(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec] = (),
        response_format: JsonObject | None = None,
    ) -> ChatResult:
        self.asked.append("\n".join(message.content for message in messages))
        return ChatResult(
            message=AssistantMessage(content=json.dumps(self.answer)),
            done_reason="stop",
            prompt_tokens=0,
            cached_prompt_tokens=0,
            output_tokens=0,
            duration_s=0.0,
        )


@pytest.fixture
def reader() -> FakeReader:
    return FakeReader()


@pytest.fixture
def api(reader: FakeReader) -> Iterator[TestClient]:
    sources = replace(
        my_sources(), open_board=FakeBA().open, pick_reader=lambda: reader
    )
    with local_client(create_app(sources)) as client:
        yield client


def _upload(
    api: TestClient, data: bytes, file_name: str = "cv.md", **form: str
) -> Response:
    return api.post("/profile/cv", files={"cv": (file_name, data)}, data=form)


def _visible(answer: Response) -> str:
    assert answer.status_code == 200
    return "".join("█" if piece["hidden"] else piece["text"] for piece in answer.json())


@pytest.mark.usefixtures("sample_files")
def test_a_cv_comes_back_with_its_contact_details_marked(api: TestClient) -> None:
    """The name comes from my ``me.toml``."""
    answer = _upload(api, CV.encode())
    assert (answer.status_code, answer.json()) == (200, PIECES)


@pytest.mark.usefixtures("sample_files")
def test_the_name_in_the_request_counts_more_than_mine(api: TestClient) -> None:
    answer = _upload(api, b"Erika, Mara", name=" Erika Mustermann ")
    assert _visible(answer) == "█, Mara"
    assert _visible(_upload(api, b"Erika, Mara", name="  ")) == "Erika, █"


def test_without_any_name_it_asks_for_one(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    answer = _upload(api, CV.encode())
    assert answer.status_code == 409
    assert answer.json() == {"detail": "say your name, so that the app can hide it"}
    assert caplog.messages == [f"{me_file()}: No such file or directory"]
    assert _visible(_upload(api, CV.encode(), name="Mara Beispiel")).startswith("█ █")


def test_a_pdf_is_read_too(api: TestClient) -> None:
    pdf = typst.Compiler().compile(b"Erika Mustermann, Vue 3", format="pdf")
    assert isinstance(pdf, bytes)
    # The name of the file is of no use but for its ending.
    for file_name in ("cv.pdf", "Erika Mustermann.PDF", "../../Erika/cv.pdf"):
        answer = _upload(api, pdf, file_name, name="Erika Mustermann")
        assert _visible(answer) == "█ █, Vue 3"


def _scan() -> bytes:
    """A PDF without any text."""
    writer, file = PdfWriter(), BytesIO()
    writer.add_blank_page(width=100, height=100)
    writer.write(file)
    return file.getvalue()


@pytest.mark.parametrize(
    ("file_name", "data", "reason"),
    [
        ("cv.pdf", _scan(), "the PDF has no readable text, perhaps it is a scan; "),
        ("cv.docx", b"Vue 3", "the DOCX cannot be parsed; "),
        ("cv.md", b" \n", "the CV is empty"),
        ("cv.txt", b"x" * 8001, "the CV has 8,001 characters; "),
        ("cv.txt", b"x" * (MAX_CV_BYTES + 5), "the file is larger than 10 MB"),
        ("cv.odt", b"Vue 3", "only .md, .txt, .pdf and .docx CVs are supported"),
        ("cv", b"Vue 3", "only .md, "),
        # As the end of a file name, both would be an error of the PC.
        ("cv." + "x" * 300, b"Vue 3", "only .md, "),
        ("cv.Erika Mustermann", b"Vue 3", "only .md, "),
    ],
)
def test_a_cv_that_cant_be_read_says_why(
    api: TestClient,
    caplog: pytest.LogCaptureFixture,
    file_name: str,
    data: bytes,
    reason: str,
) -> None:
    """Without the path, which only means something to the app."""
    answer = _upload(api, data, file_name, name="Erika Mustermann")
    assert answer.status_code == 409
    assert answer.json()["detail"].startswith(reason)
    assert caplog.messages == []


def test_nothing_of_the_cv_is_left(
    api: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(temporary))
    before = sorted(tmp_path.rglob("*"))
    long_cv = b"Vue 3" + b" " * 2_000_000  # so large that the upload needs a file too
    for data in (CV.encode(), long_cv, b""):
        _upload(api, data, name="Mara Beispiel")
    assert sorted(tmp_path.rglob("*")) == before


# What is left of the CV of the sample person after the first step.
VISIBLE = """\
2022 – 2026 Softwareentwicklerin, Muster Web GmbH, Hamburg
Vue 3, Rust, TypeScript, PostgreSQL, Git
B.Sc. Medieninformatik
Deutsch: Muttersprache, Englisch: C2"""


def _draft(api: TestClient, text: str = VISIBLE) -> Response:
    return api.post("/profile/draft", json={"text": text})


@pytest.mark.usefixtures("sample_files")
def test_my_saved_profile_stays_and_i_see_what_has_changed(
    api: TestClient, reader: FakeReader
) -> None:
    before = profile_file().read_bytes()
    saved = api.get("/profile").json()
    assert saved == json.loads(before)

    answer = _draft(api)
    assert answer.status_code == 200
    assert answer.json() == {
        "profile": saved,
        "new": {
            "search_terms": ["Webentwickler"],
            "skills": ["Rust"],
            "roles": [
                {"title": "Softwareentwicklerin", "start_year": 2022, "end_year": 2026}
            ],
            "education": [],
            "languages": [{"language": "Englisch", "level": "C2"}],
        },
        "gone": {
            "search_terms": [],
            "skills": ["Node.js"],
            "roles": [
                {"title": "Softwareentwicklerin", "start_year": 2022, "end_year": 2025}
            ],
            "education": [],
            "languages": [{"language": "Englisch", "level": "C1"}],
        },
        "left_out": [{"field": "skills", "value": "Docker", "reason": "not in the CV"}],
    }
    assert profile_file().read_bytes() == before  # it saves nothing
    [asked] = reader.asked
    assert f"<cv>\n{VISIBLE}\n</cv>" in asked
    assert "Mara" not in asked  # it gets nothing else about me


def test_without_a_saved_profile_i_start_with_the_new_one(
    api: TestClient, reader: FakeReader
) -> None:
    assert api.get("/profile").status_code == 409
    reader.answer["city"] = "Bremen"  # not in the CV, but I don't have to know that
    empty: dict[str, list[object]] = {
        "search_terms": [],
        "skills": [],
        "roles": [],
        "education": [],
        "languages": [],
    }
    answer = _draft(api).json()
    assert answer["profile"] == {
        "version": 1,
        "search_terms": ["Webentwickler"],
        "city": None,  # I have no me.toml yet
        "radius_km": 25,
        "skills": ["Vue 3", "Rust"],
        "roles": [
            {"title": "Softwareentwicklerin", "start_year": 2022, "end_year": 2026}
        ],
        "education": [],
        "languages": [{"language": "Englisch", "level": "C2"}],
    }
    assert (answer["new"], answer["gone"]) == (empty, empty)
    assert [entry["value"] for entry in answer["left_out"]] == ["Docker"]
    assert not profile_file().exists()


@pytest.mark.usefixtures("sample_files")
@pytest.mark.parametrize(
    ("line", "city"),
    [
        ("10115 Berlin", "Berlin"),
        ("D-61348 Bad Homburg", "Bad Homburg"),
        ("1010 Wien", "Wien"),
        ("Berlin", "Berlin"),
        ("10115", None),
    ],
)
def test_the_city_comes_from_my_me_toml(
    api: TestClient, line: str, city: str | None
) -> None:
    profile_file().unlink()
    text = me_file().read_text("utf-8")
    me_file().write_text(text.replace("10115 Berlin", line), "utf-8")
    assert _draft(api).json()["profile"]["city"] == city


@pytest.mark.usefixtures("sample_files")
def test_a_damaged_profile_costs_no_request(
    api: TestClient, reader: FakeReader
) -> None:
    profile_file().write_text("broken")
    answer = _draft(api)
    assert answer.status_code == 409
    assert answer.json()["detail"].startswith("there is no profile that can be used")
    assert reader.asked == []


NO_ANSWER = {"detail": "the model gave no usable answer, the terminal says why"}


def test_an_answer_that_is_no_profile(
    api: TestClient, reader: FakeReader, caplog: pytest.LogCaptureFixture
) -> None:
    """My saved profile is fine, so the 409 for it would be wrong."""
    reader.answer = {"search_terms": "Geheim"}
    answer = _draft(api)
    assert (answer.status_code, answer.json()) == (502, NO_ANSWER)
    [message] = caplog.messages
    assert message.startswith("The model's profile is not valid: search_terms: ")
    assert "Geheim" not in message


@pytest.mark.usefixtures("sample_files")
def test_by_default_the_model_in_my_settings_reads_it(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    asked: list[httpx.Request] = []

    def refuse(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(401)

    model = partial(OpenAIChat, transport=httpx.MockTransport(refuse))
    monkeypatch.setattr("cover_letter_agent.my_runs.OpenAIChat", model)
    with local_client(create_app(my_sources())) as api:
        answer = _draft(api)
        monkeypatch.delenv("LLM_API_KEY")
        without_a_key = _draft(api)
    assert [str(request.url) for request in asked] == [
        "https://llm.example/v1/chat/completions"
    ]
    assert (answer.status_code, answer.json()) == (502, NO_ANSWER)
    assert caplog.messages[0] == "first: HTTP 401. Check LLM_API_KEY in .env"
    assert without_a_key.status_code == 409


@pytest.mark.parametrize("text", ["", " \n ", "Geheim " * 1200])
def test_a_wrong_text_is_not_repeated_in_the_error(
    api: TestClient, reader: FakeReader, text: str
) -> None:
    """FastAPI's own answer would hold all of the CV."""
    answer = _draft(api, text)
    assert answer.status_code == 422
    [error] = answer.json()["detail"]
    assert error["loc"] == ["body", "text"]
    assert error["msg"].startswith("String should have at ")
    assert "Geheim" not in answer.text
    assert reader.asked == []


def _choose(api: TestClient) -> dict[str, object]:
    """What the page does: takes the new skills and drops the ones that are gone."""
    answer = _draft(api).json()
    profile: dict[str, object] = answer["profile"]
    skills = [*answer["profile"]["skills"], *answer["new"]["skills"]]
    gone = answer["gone"]["skills"]
    return profile | {"skills": [skill for skill in skills if skill not in gone]}


@pytest.mark.usefixtures("sample_files")
def test_a_saved_profile_counts_at_once(api: TestClient) -> None:
    chosen = _choose(api) | {"city": "Kiel"}
    assert chosen["skills"] == ["Vue 3", "TypeScript", "PostgreSQL", "Git", "Rust"]
    answer = api.put("/profile", json=chosen)
    assert (answer.status_code, answer.json()) == (200, chosen)
    assert json.loads(profile_file().read_bytes()) == chosen
    assert api.get("/profile").json() == chosen
    found = api.post("/jobs/search", json={}).json()
    assert (found["search"]["where"], found["search"]["is_own"]) == ("Kiel", False)


def test_the_first_profile_needs_no_folder(api: TestClient) -> None:
    assert api.get("/setup").json()["profile"] == "missing"
    assert api.put("/profile", json=_draft(api).json()["profile"]).status_code == 200
    assert api.get("/setup").json()["profile"] == "ok"


@pytest.mark.usefixtures("sample_files")
def test_a_wrong_profile_replaces_nothing(api: TestClient) -> None:
    before = profile_file().read_bytes()
    wrong = json.loads(before) | {"skills": ["Geheim " * 20]}
    answer = api.put("/profile", json=wrong)
    assert answer.status_code == 422
    assert answer.json()["detail"][0]["loc"] == ["body", "skills", 0]
    assert "Geheim" not in answer.text
    assert profile_file().read_bytes() == before


@pytest.mark.usefixtures("sample_files")
def test_a_profile_that_cant_be_written_says_so(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """My old one is still fine, so the 409 for a damaged one would be wrong."""
    profile = api.get("/profile").json()
    profile_file().unlink()
    profile_file().mkdir()  # nothing can be written over a folder
    answer = api.put("/profile", json=profile)
    assert answer.status_code == 500
    assert answer.json() == {
        "detail": "the profile can't be saved, the terminal says why"
    }
    [message] = caplog.messages
    assert message.startswith(f"{profile_file()}: cannot write the file (")


@pytest.mark.usefixtures("demo_letters")
def test_the_demo_saves_into_a_copy() -> None:
    before = PROFILE_FILE.read_bytes()
    app = create_app(demo_sources())
    with local_client(app) as api:
        assert api.get("/profile").json() == json.loads(before)
        chosen = _choose(api)
        assert api.put("/profile", json=chosen).status_code == 200
        assert api.get("/profile").json() == chosen
        copy: Path = app.state.profile_file
        assert json.loads(copy.read_bytes()) == chosen
    assert not copy.parent.exists()
    assert PROFILE_FILE.read_bytes() == before
    with local_client(create_app(demo_sources())) as api:  # the next demo
        assert api.get("/profile").json() == json.loads(before)


@pytest.mark.usefixtures("demo_letters")
def test_the_demo_reads_a_cv_without_a_model() -> None:
    """It always knows the same profile, so the CV decides what is left of it."""
    with local_client(create_app(demo_sources())) as api:
        answer = _draft(api, "Vue 3, TypeScript, HTML, CSS, Playwright").json()
    assert answer["new"]["skills"] == []
    assert answer["gone"]["skills"] == ["Node.js", "PostgreSQL", "Python", "Git"]
    assert "Python" in [entry["value"] for entry in answer["left_out"]]
