"""The profile from a CV, asked over HTTP as the web app does it."""

from collections.abc import Iterator
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pytest
import typst
from ba import FakeBA, local_client
from fastapi.testclient import TestClient
from httpx2 import Response  # the answers of TestClient
from job_match_agent.cv import MAX_CV_BYTES
from pypdf import PdfWriter

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.sources import my_sources
from cover_letter_agent.paths import me_file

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


@pytest.fixture
def api() -> Iterator[TestClient]:
    app = create_app(replace(my_sources(), open_board=FakeBA().open))
    with local_client(app) as client:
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
