import asyncio
import json
import logging
import signal
import socket
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import suppress
from functools import partial
from importlib.metadata import entry_points
from pathlib import Path
from subprocess import PIPE, Popen
from typing import Self

import httpx
import pytest
from fastapi import FastAPI
from jobsuche_client import JobDetails, JobsucheError
from pdfs import JPG, PNG, count_pictures, pdf_text, squeezed

from cover_letter_agent.cli import main
from cover_letter_agent.demo.files import ME_FILE
from cover_letter_agent.inputs.load import SAMPLES, load_sample
from cover_letter_agent.llm.client import OpenAIChat
from cover_letter_agent.paths import (
    data_folder,
    letters_folder,
    me_file,
    profile_file,
    runs_db,
    signature_file,
)
from cover_letter_agent.writer.types import (
    Draft,
    LetterRequest,
    Paragraph,
    WriterError,
)

type Capsys = pytest.CaptureFixture[str]

SAMPLE = load_sample()
JOB = f"{SAMPLE.job.title}, {SAMPLE.job.employer}"
CHECK_ADDRESS = (
    "address: the place of work from the ad, so check if the company is there\n"
)
SAMPLE_FACTS = (
    "facts: paragraph 1: F1 | paragraph 2: F1\nnot in your facts: Kubernetes\n"
)
REF = "10000-1234567890-S"
SETTINGS = """\
LLM_BASE_URL=https://llm.example/v1
LLM_MODEL=first,second
LLM_API_KEY=xq7-Zw93
"""
SAMPLE_HEADING = """\
An: Beispiel Software GmbH
    Beispielallee 5
    10117 Berlin
Betreff: Bewerbung als Softwareentwickler Frontend
    Ihre Anzeige bei der Arbeitsagentur, Referenznummer 10000-0000000000-S

"""
LETTER = """\
An: Muster AG
Betreff: Bewerbung als Backend-Entwickler
    Ihre Anzeige bei der Arbeitsagentur, Referenznummer 10000-1234567890-S

Sehr geehrte Damen und Herren,

seit 2019 baue ich Webanwendungen.

Meinen Bachelor habe ich in Berlin gemacht.

Über eine Einladung zu einem Gespräch freue ich mich.

Mit freundlichen Grüßen
"""


class FakeClient:
    """Knows one job ad, REF. Its title and employer differ from the sample's."""

    def __init__(self, *, timeout: float, max_retries: int) -> None:
        assert (timeout, max_retries) == (10.0, 1)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        pass

    async def details(self, reference_number: str) -> JobDetails:
        if reference_number != REF:
            raise JobsucheError(404, "https://rest.arbeitsagentur.de/jobdetails/MTAw")
        return JobDetails.model_validate(
            {
                "referenznummer": REF,
                "stellenangebotsTitel": "Backend-Entwickler (m/w/d)",
                "firma": "Muster AG",
                "stellenangebotsart": "ARBEIT",
                "stellenangebotsBeschreibung": "Wir suchen Verstärkung.",
            }
        )


@pytest.fixture(autouse=True)
def client(monkeypatch: pytest.MonkeyPatch) -> None:
    """For every test, so that none reaches the network."""
    monkeypatch.setattr("cover_letter_agent.cli.JobsucheClient", FakeClient)


class FakeService:
    """The service with the models. All of them write LETTER."""

    def __init__(self) -> None:
        self.status = 200
        self.years: list[int] = []  # what the next letters say instead of 2019
        self.prompts: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        _, prompt = json.loads(request.content)["messages"]
        self.prompts.append(prompt["content"])
        year = self.years.pop(0) if self.years else 2019
        answer = {
            "gaps": ["NestJS", "React"],
            "paragraphs": [
                {
                    "facts": ["F1", "F2"],
                    "text": f"Seit {year} baue ich Webanwendungen.",
                },
                {
                    "facts": ["F4"],
                    "text": "Meinen Bachelor habe ich in Berlin gemacht.",
                },
            ],
        }
        choice = {"message": {"content": json.dumps(answer)}}
        return httpx.Response(self.status, json={"choices": [choice]})


@pytest.fixture
def service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeService:
    """The settings are in ``.env``, and the models answer."""
    (tmp_path / ".env").write_text(SETTINGS)
    service = FakeService()
    client = partial(OpenAIChat, transport=httpx.MockTransport(service))
    monkeypatch.setattr("cover_letter_agent.my_runs.OpenAIChat", client)
    return service


@pytest.fixture
def my_files() -> None:
    """A profile and a me.toml that differ from the samples."""
    for sample, file, changes in [
        ("profile.json", profile_file(), [("C1", "B2")]),
        ("me.toml", me_file(), [("Mara", "Kim"), ("Von 2022", "Von 2019")]),
    ]:
        file.parent.mkdir()
        (SAMPLES / sample).copy(file)
        for old, new in changes:
            _change(file, old, new)


def _change(file: Path, old: str, new: str) -> None:
    text = file.read_text(encoding="utf-8")
    assert old in text
    file.write_text(text.replace(old, new), encoding="utf-8")


@pytest.fixture
def my_run_id(my_files: None, service: FakeService, capsys: Capsys) -> str:
    """A letter for a real ad that waits for a decision."""
    assert main(["draft", REF]) == 0
    assert main(["list"]) == 0
    return capsys.readouterr().out.splitlines()[-1].split()[0]


@pytest.fixture
def run_id(capsys: Capsys) -> str:
    """A new letter that waits for a decision."""
    assert main(["draft", "--sample"]) == 0
    assert main(["list"]) == 0
    last_line = capsys.readouterr().out.splitlines()[-1]
    return last_line.split()[0]


@pytest.fixture
def letter(run_id: str, capsys: Capsys) -> str:
    """That letter, with its heading."""
    assert main(["show", run_id]) == 0
    return capsys.readouterr().out.removesuffix("\n")


def _pdf(run_id: str, name: str = "Mara_Beispiel") -> Path:
    """Where ``approve`` puts the letter."""
    return letters_folder() / run_id / f"Anschreiben_{name}.pdf"


def _assert_exported(run_id: str, letter: str) -> None:
    """The PDF holds each line that ``show`` printed, without the two labels."""
    pdf = pdf_text(_pdf(run_id))
    for line in letter.splitlines():
        text = line.removeprefix("An:").removeprefix("Betreff:")
        assert squeezed(text) in pdf


def _next_commands(run_id: str) -> str:
    return (
        "next:\n"
        f"  cover-letter approve {run_id}\n"
        f"  cover-letter edit {run_id} FILE\n"
        f'  cover-letter send-back {run_id} "COMMENT"\n'
    )


def _let_the_writer_raise(patch: pytest.MonkeyPatch, error: Exception) -> None:
    class Writer:
        async def write(self, request: LetterRequest) -> Draft:
            raise error

    patch.setattr("cover_letter_agent.my_runs.FakeWriter", Writer)


@pytest.fixture
def ctrl_c() -> Iterator[None]:
    """Turns Ctrl+C on. It is off if a script starts the tests with ``&``."""
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, before)


def _press_ctrl_c_while_the_writer_works(
    patch: pytest.MonkeyPatch, *drafts: Draft
) -> None:
    """After it has given ``drafts``. Needs the fixture ``ctrl_c``."""
    left = list(drafts)

    class Writer:
        async def write(self, request: LetterRequest) -> Draft:
            if left:
                return left.pop(0)
            signal.raise_signal(signal.SIGINT)
            await asyncio.sleep(10)
            raise AssertionError("Ctrl+C did nothing")

    patch.setattr("cover_letter_agent.my_runs.FakeWriter", Writer)


def _assert_one_error_line(capsys: Capsys, *parts: str) -> None:
    out, err = capsys.readouterr()
    assert out == ""
    [line] = err.splitlines()
    assert line.startswith("cover-letter: error: ")
    for part in parts:
        assert part in line


def test_the_command_is_installed() -> None:
    [script] = entry_points(group="console_scripts", name="cover-letter")
    assert script.load() is main


def test_draft_prints_the_letter_and_what_comes_next(capsys: Capsys) -> None:
    assert main(["draft", "--sample"]) == 0
    drafted = capsys.readouterr()
    assert main(["list"]) == 0
    listed = capsys.readouterr()

    run_id = listed.out.split()[0]
    assert listed.out == f"{run_id}  waiting     version 1  problems: 0  {JOB}\n"
    assert listed.err == ""
    assert drafted.out.startswith(f"{SAMPLE_HEADING}Sehr geehrte Damen und Herren,\n\n")
    assert SAMPLE.job.title in drafted.out
    assert drafted.err == (
        f"\nrun {run_id}, version 1: waiting for your decision\n"
        f"job: {JOB}\n{CHECK_ADDRESS}{SAMPLE_FACTS}problems: none\n"
        f"{_next_commands(run_id)}"
    )
    assert main(["show", run_id]) == 0
    assert capsys.readouterr() == drafted


@pytest.mark.usefixtures("my_files")
def test_a_model_writes_the_letter_for_a_real_ad(
    service: FakeService, capsys: Capsys
) -> None:
    assert main(["draft", f" {REF} "]) == 0
    out, err = capsys.readouterr()
    assert out == LETTER
    assert err.startswith("asking first ...\n\nrun ")
    assert (
        "\njob: Backend-Entwickler (m/w/d), Muster AG\n"
        "facts: paragraph 1: F1, F2 | paragraph 2: F4\n"
        "not in your facts: NestJS, React\n"
        "problems: none\n"
    ) in err

    [prompt] = service.prompts
    assert "Job: Backend-Entwickler (m/w/d)\nCompany: Muster AG\n" in prompt
    assert "F1: Von 2019 bis 2025 habe ich" in prompt
    assert "Englisch gut" in prompt

    assert main(["list"]) == 0
    run_id = capsys.readouterr().out.split()[0]
    assert main(["approve", run_id]) == 0
    assert pdf_text(_pdf(run_id, "Kim_Beispiel")).startswith("KimBeispiel")


def test_decisions_use_my_files_as_they_are_now(
    my_run_id: str, service: FakeService, capsys: Capsys
) -> None:
    _change(profile_file(), "B2", "A2")
    _change(me_file(), "Von 2019 bis 2025", "Seit 2019")
    assert main(["send-back", my_run_id, "Bitte kürzer."]) == 0
    sent_back = capsys.readouterr()
    assert "Englisch Grundkenntnisse" in service.prompts[-1]
    assert "F1: Seit 2019 habe ich" in service.prompts[-1]
    assert "The applicant's comment: Bitte kürzer.\n" in service.prompts[-1]
    assert "\nchanged and loaded again: profile, me.toml\n" in sent_back.err
    assert main(["show", my_run_id]) == 0
    shown = capsys.readouterr()
    assert (shown.out, f"asking first ...\n{shown.err}") == sent_back

    _change(me_file(), "030 23125001", "")
    assert main(["approve", my_run_id]) == 1
    _assert_one_error_line(capsys, "contact.phone: is empty")

    _change(me_file(), 'phone = ""', 'phone = "030 23125999"')
    exported = _pdf(my_run_id, "Kim_Beispiel")
    assert main(["approve", my_run_id]) == 0
    assert capsys.readouterr() == (
        f"{exported}\n",
        "changed and loaded again: me.toml\n",
    )
    assert squeezed("030 23125999") in pdf_text(exported)


def test_an_approval_after_i_have_corrected_a_fact(
    my_run_id: str, capsys: Capsys
) -> None:
    _change(me_file(), "Von 2019", "Von 2020")
    assert main(["approve", my_run_id]) == 1
    out, err = capsys.readouterr()
    assert out == LETTER
    assert "your facts have changed, and the check found a new problem" in err
    assert "\nchanged and loaded again: me.toml\n" in err
    assert "\nproblem: paragraph 1: the number 2019 is not in any fact" in err

    # It has said already that the file has changed.
    assert main(["approve", my_run_id]) == 0
    assert capsys.readouterr() == (f"{_pdf(my_run_id, 'Kim_Beispiel')}\n", "")


@pytest.mark.usefixtures("my_files")
def test_the_model_corrects_a_false_claim(service: FakeService, capsys: Capsys) -> None:
    service.years = [2018]
    assert main(["draft", REF]) == 0
    out, err = capsys.readouterr()
    assert out == LETTER
    problem = "paragraph 1: the number 2018 is not in any fact of Muster Web"
    assert err.startswith(
        "asking first ...\n"
        "the check found problems in version 1, now correcting them:\n"
        f"  {problem}\n"
        "asking first ...\n"
        "\nrun "
    )
    assert ", version 2: waiting for your decision\n" in err
    assert "\nproblems: none\n" in err

    _, correction = service.prompts
    # As it stands in the letter: small after the salutation.
    assert "\nseit 2018 baue ich Webanwendungen.\n" in correction
    assert f"\n- {problem}\n" in correction


def test_a_claim_that_stays_false_does_not_block_the_approval(
    my_run_id: str, service: FakeService, capsys: Capsys
) -> None:
    """The model writes 2019 in each letter, but now my facts say 2020."""
    _change(me_file(), "Von 2019", "Von 2020")
    assert main(["send-back", my_run_id, "Bitte kürzer."]) == 0
    assert (
        "\nproblem: paragraph 1: the number 2019 is not in any fact of Muster Web\n"
    ) in capsys.readouterr().err
    assert len(service.prompts) == 3  # two drafts and one correction
    assert main(["approve", my_run_id]) == 0


@pytest.mark.usefixtures("my_files")
def test_a_sample_never_gets_my_files_or_a_model(
    run_id: str, service: FakeService, monkeypatch: pytest.MonkeyPatch, capsys: Capsys
) -> None:
    assert main(["send-back", run_id, "Bitte kürzer."]) == 0
    out, err = capsys.readouterr()
    assert "Von 2022 bis 2025" in out
    assert "changed" not in err

    with monkeypatch.context() as patch:
        _let_the_writer_raise(patch, WriterError("the writer gave up"))
        assert main(["send-back", run_id, "Bitte kürzer."]) == 1
    assert main(["retry", run_id]) == 0
    assert service.prompts == []

    signature_file().write_bytes(PNG)
    assert main(["approve", run_id]) == 0
    assert pdf_text(_pdf(run_id)).startswith("MaraBeispiel")
    assert count_pictures(_pdf(run_id)) == 0


def test_a_jpg_of_my_signature_gives_1_and_retry_takes_the_png(
    my_run_id: str, capsys: Capsys
) -> None:
    jpg = signature_file().with_suffix(".jpg")
    jpg.write_bytes(JPG)
    assert main(["approve", my_run_id]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith(f"cover-letter: error: {jpg}: convert this picture to signa")
    assert not letters_folder().exists()

    signature_file().write_bytes(PNG)
    assert main(["retry", my_run_id]) == 0
    assert count_pictures(_pdf(my_run_id, "Kim_Beispiel")) == 1


def test_without_settings_draft_gives_1_before_it_loads_anything(
    capsys: Capsys,
) -> None:
    """There are no files of mine either, but the settings come first."""
    assert main(["draft", REF]) == 1
    _assert_one_error_line(
        capsys, "LLM_API_KEY: Field required", "Copy .env.example to "
    )
    assert not runs_db().exists()


def test_only_a_new_draft_needs_the_settings(
    my_run_id: str, tmp_path: Path, capsys: Capsys
) -> None:
    (tmp_path / ".env").unlink()
    assert main(["show", my_run_id]) == 0
    before = capsys.readouterr()

    assert main(["send-back", my_run_id, "Bitte kürzer."]) == 1
    _assert_one_error_line(capsys, "LLM_API_KEY: Field required")
    assert main(["show", my_run_id]) == 0
    assert capsys.readouterr() == before

    file = tmp_path / "letter.txt"
    file.write_text(LETTER, encoding="utf-8")
    assert main(["edit", my_run_id, str(file)]) == 0
    assert main(["approve", my_run_id]) == 0
    assert main(["discard", my_run_id]) == 0


def test_if_no_model_answers_the_run_can_be_retried(
    my_run_id: str, service: FakeService, tmp_path: Path, capsys: Capsys
) -> None:
    service.status = 404
    assert main(["send-back", my_run_id, "Bitte kürzer."]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith(
        "asking first ...\n"
        "first: HTTP 404, next: second\n"
        "second: HTTP 404\n"
        "cover-letter: error: no model gave a usable answer (first: HTTP 404, second: "
        "HTTP 404). Check LLM_MODEL and LLM_BASE_URL in .env\n"
        f"\nrun {my_run_id}, version 1: failed\n"
    )

    # Without the settings a retry changes nothing.
    (tmp_path / ".env").unlink()
    assert main(["retry", my_run_id]) == 1
    _assert_one_error_line(capsys, "LLM_API_KEY: Field required")

    (tmp_path / ".env").write_text(SETTINGS)
    service.status = 200
    assert main(["retry", my_run_id]) == 0
    out, err = capsys.readouterr()
    assert out == LETTER
    assert f"\nrun {my_run_id}, version 2: waiting for your decision\n" in err


def test_a_send_back_with_contact_details_reaches_no_model(
    my_run_id: str, service: FakeService, tmp_path: Path, capsys: Capsys
) -> None:
    file = tmp_path / "letter.txt"
    file.write_text(f"{LETTER}\nKim Beispiel\n", encoding="utf-8")
    assert main(["edit", my_run_id, str(file)]) == 0
    capsys.readouterr()
    assert main(["send-back", my_run_id, "Bitte kürzer."]) == 1
    _assert_one_error_line(capsys, "the letter holds your contact details (name)")
    assert len(service.prompts) == 1  # only the first draft


@pytest.mark.usefixtures("my_files", "service")
def test_a_wrong_ref_gives_1_and_saves_no_run(capsys: Capsys) -> None:
    assert main(["draft", "10000-0"]) == 1
    _assert_one_error_line(capsys, "there is no job ad '10000-0'")
    assert not runs_db().exists()


@pytest.mark.usefixtures("my_files", "service")
@pytest.mark.parametrize(
    ("file", "problem"),
    [
        (
            profile_file,
            "no profile yet, make one from your CV or save one with job-match-mcp "
            "first",
        ),
        (me_file, "No such file or directory"),
    ],
)
def test_a_missing_file_gives_1_and_saves_no_run(
    file: Callable[[], Path], problem: str, capsys: Capsys
) -> None:
    file().unlink()
    assert main(["draft", REF]) == 1
    _assert_one_error_line(capsys, f"{file()}: {problem}")
    assert not runs_db().exists()


def test_approve_exports_the_letter_and_prints_its_path(
    run_id: str, letter: str, capsys: Capsys
) -> None:
    exported = _pdf(run_id)
    assert not letters_folder().exists()

    assert main(["approve", run_id]) == 0
    assert capsys.readouterr() == (f"{exported}\n", "")
    _assert_exported(run_id, letter)

    assert main(["show", run_id]) == 0
    out, err = capsys.readouterr()
    assert out == f"{letter}\n"
    assert err == f"\nrun {run_id}, version 1: exported to {exported}\njob: {JOB}\n"

    assert main(["list"]) == 0
    assert capsys.readouterr() == ("", "no letter is left to export\n")


def test_show_and_edit_do_not_change_the_letter(
    run_id: str, letter: str, tmp_path: Path, capsys: Capsys
) -> None:
    """``cover-letter show RUN > letter.txt``, then ``edit`` with the same file."""
    file = tmp_path / "letter.txt"
    assert main(["show", run_id]) == 0
    file.write_text(capsys.readouterr().out, encoding="utf-8")

    assert main(["edit", run_id, str(file)]) == 0
    out, err = capsys.readouterr()
    assert out == f"{letter}\n"
    assert SAMPLE_FACTS in err  # the text is still the model's
    assert main(["approve", run_id]) == 0
    _assert_exported(run_id, letter)


def test_edit_changes_only_what_is_in_the_file(
    run_id: str, letter: str, tmp_path: Path, capsys: Capsys
) -> None:
    file = tmp_path / "subject.txt"
    file.write_text("\nBetreff: Bewerbung als Entwicklerin\n", encoding="utf-8")
    assert main(["edit", run_id, str(file)]) == 0
    out, err = capsys.readouterr()
    company, _, rest = letter.partition("Betreff: ")
    text = rest.partition("\n\n")[2]
    assert out == f"{company}Betreff: Bewerbung als Entwicklerin\n\n{text}\n"
    assert SAMPLE_FACTS in err


def test_edit_takes_a_file_from_a_windows_editor(
    run_id: str, tmp_path: Path, capsys: Capsys
) -> None:
    letter = "An: Muster AG\r\nBetreff: Neu\r\n\r\nGuten Tag,\r\nschöne Grüße\r\n"
    file = tmp_path / "letter.txt"
    file.write_bytes(b"\xef\xbb\xbf" + letter.encode())

    assert main(["edit", run_id, str(file)]) == 0
    assert capsys.readouterr().out == letter.replace("\r\n", "\n")
    assert not letters_folder().exists()

    assert main(["approve", run_id]) == 0
    _assert_exported(run_id, letter)


def test_edit_prints_the_problems_and_what_comes_next(
    run_id: str, tmp_path: Path, capsys: Capsys
) -> None:
    file = tmp_path / "letter.txt"
    file.write_text("Zeile\n" * 60, encoding="utf-8")

    assert main(["edit", run_id, str(file)]) == 0
    assert capsys.readouterr().err == (
        f"\nrun {run_id}, version 2: waiting for your decision\njob: {JOB}\n"
        # My own lines are a typed fact now.
        f"{CHECK_ADDRESS}facts: paragraph 1: T1\nnot in your facts: Kubernetes\n"
        f"problem: the letter needs 2 pages\n{_next_commands(run_id)}"
    )
    assert main(["list"]) == 0
    assert capsys.readouterr().out == (
        f"{run_id}  waiting     version 2  problems: 1  {JOB}\n"
    )


def test_send_back_prints_the_new_draft(run_id: str, capsys: Capsys) -> None:
    assert main(["send-back", run_id, "Bitte kürzer."]) == 0
    out, err = capsys.readouterr()
    assert "Bitte kürzer." in out
    assert _next_commands(run_id) in err
    assert not letters_folder().exists()


@pytest.mark.parametrize(
    "arguments",
    [
        ["show", "nope"],
        ["approve", "nope"],
        ["send-back", "nope", "Text"],
        ["retry", "nope"],
        ["discard", "nope"],
    ],
)
def test_an_unknown_run_gives_1(arguments: list[str], capsys: Capsys) -> None:
    assert main(arguments) == 1
    _assert_one_error_line(capsys, "there is no run 'nope', see 'cover-letter list'")


def test_a_second_approval_gives_1(run_id: str, capsys: Capsys) -> None:
    assert main(["approve", run_id]) == 0
    capsys.readouterr()
    assert main(["approve", run_id]) == 1
    _assert_one_error_line(capsys, run_id, "is exported, not waiting")


def test_a_failed_export_gives_1_and_retry_exports_the_letter(
    run_id: str, letter: str, capsys: Capsys
) -> None:
    letters_folder().write_text("a file where the folder should be")
    status = (
        f"\nrun {run_id}, version 1: failed\njob: {JOB}\n"
        "the letter wasn't exported, version 1 is still saved\n"
        f"next:\n  cover-letter retry {run_id}\n  cover-letter approve {run_id}\n"
        f"  cover-letter edit {run_id} FILE\n"
        f'  cover-letter send-back {run_id} "COMMENT"\n'
        f"  cover-letter discard {run_id}\n"
    )

    assert main(["approve", run_id]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    error, _, rest = err.partition("\n")
    assert error.startswith("cover-letter: error: ")
    assert str(letters_folder()) in error
    assert rest == status

    assert main(["show", run_id]) == 0
    assert capsys.readouterr() == (f"{letter}\n", status)

    letters_folder().unlink()
    assert main(["retry", run_id]) == 0
    assert capsys.readouterr() == (f"{_pdf(run_id)}\n", "")
    _assert_exported(run_id, letter)


def test_a_failed_draft_is_listed_and_can_be_retried(
    monkeypatch: pytest.MonkeyPatch, capsys: Capsys
) -> None:
    with monkeypatch.context() as patch:
        _let_the_writer_raise(patch, WriterError("the model answered with HTTP 503"))
        assert main(["draft", "--sample"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("cover-letter: error: the model answered with HTTP 503\n\n")

    assert main(["list"]) == 0
    listed = capsys.readouterr().out
    run_id = listed.split()[0]
    assert listed == f"{run_id}  failed      version 0  problems: 0  {JOB}\n"
    assert err.endswith(
        f"\nrun {run_id}, version 0: failed\njob: {JOB}\nthe letter wasn't written\n"
        f"next:\n  cover-letter retry {run_id}\n  cover-letter discard {run_id}\n"
    )

    assert main(["approve", run_id]) == 1
    _assert_one_error_line(capsys, "has no letter yet, retry or discard it")

    assert main(["retry", run_id]) == 0
    out, err = capsys.readouterr()
    assert SAMPLE.job.title in out
    assert _next_commands(run_id) in err


def test_after_a_failed_send_back_the_last_letter_can_be_approved(
    run_id: str, letter: str, monkeypatch: pytest.MonkeyPatch, capsys: Capsys
) -> None:
    _let_the_writer_raise(monkeypatch, WriterError("the model answered with HTTP 503"))
    assert main(["send-back", run_id, "Bitte kürzer."]) == 1
    out, err = capsys.readouterr()
    assert out == ""  # not the last letter, it isn't what I asked for
    assert "the new letter wasn't written, version 1 is still saved" in err

    assert main(["approve", run_id]) == 0
    _assert_exported(run_id, letter)


@pytest.mark.usefixtures("ctrl_c")
def test_ctrl_c_gives_130_and_the_last_letter_can_be_approved(
    run_id: str, letter: str, monkeypatch: pytest.MonkeyPatch, capsys: Capsys
) -> None:
    with monkeypatch.context() as patch:
        _press_ctrl_c_while_the_writer_works(patch)
        assert main(["send-back", run_id, "Bitte kürzer."]) == 130
    line = "stopped, 'cover-letter list' shows what is saved\n"
    assert capsys.readouterr() == ("", line)

    assert main(["list"]) == 0
    assert capsys.readouterr().out == (
        f"{run_id}  unfinished  version 1  problems: 0  {JOB}\n"
    )
    assert main(["show", run_id]) == 0
    assert capsys.readouterr() == (
        f"{letter}\n",
        f"\nrun {run_id}, version 1: unfinished, stopped or still running in another "
        f"window\njob: {JOB}\nnext:\n  cover-letter retry {run_id}\n"
        f"  cover-letter approve {run_id}\n  cover-letter edit {run_id} FILE\n"
        f'  cover-letter send-back {run_id} "COMMENT"\n'
        f"  cover-letter discard {run_id}\n",
    )

    assert main(["approve", run_id]) == 0
    _assert_exported(run_id, letter)


@pytest.mark.usefixtures("ctrl_c")
def test_approve_first_shows_a_letter_that_i_have_not_reviewed(
    run_id: str, monkeypatch: pytest.MonkeyPatch, capsys: Capsys
) -> None:
    """I press Ctrl+C while the model corrects letter 2."""
    text = "Seit 2018 baue ich Webanwendungen."
    false = Draft(paragraphs=(Paragraph(facts=("F1",), text=text),), gaps=())
    with monkeypatch.context() as patch:
        _press_ctrl_c_while_the_writer_works(patch, false)
        assert main(["send-back", run_id, "Bitte kürzer."]) == 130
    capsys.readouterr()

    assert main(["approve", run_id]) == 1
    out, err = capsys.readouterr()
    assert "seit 2018 baue ich Webanwendungen." in out
    assert err.startswith(
        "cover-letter: error: version 2 was not exported, because you haven't reviewed "
        "all of it yet. Read it, then approve it again\n"
        f"\nrun {run_id}, version 2: waiting for your decision\n"
    )
    assert "\nproblem: paragraph 1: the number 2018 is not in any fact" in err
    assert not letters_folder().exists()

    assert main(["approve", run_id]) == 0
    _assert_exported(run_id, out)


def test_a_bug_in_the_writer_keeps_its_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A TimeoutError is an OSError. An error line would show no reason for it."""
    _let_the_writer_raise(monkeypatch, TimeoutError())
    with pytest.raises(TimeoutError):
        main(["draft", "--sample"])


def test_a_retry_of_a_waiting_run_gives_1(run_id: str, capsys: Capsys) -> None:
    assert main(["retry", run_id]) == 1
    _assert_one_error_line(capsys, run_id, "is waiting, there is nothing to retry")


def test_discard_deletes_the_run(run_id: str, capsys: Capsys) -> None:
    assert main(["discard", run_id]) == 0
    assert capsys.readouterr() == ("", f"run {run_id} is deleted\n")
    assert main(["list"]) == 0
    assert capsys.readouterr() == ("", "no letter is left to export\n")


def test_serve_listens_only_on_this_pc(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[tuple[str, int, int]] = []

    def run(
        app: object,
        *,
        host: str,
        port: int,
        timeout_graceful_shutdown: int,
        **_: object,
    ) -> None:
        started.append((host, port, timeout_graceful_shutdown))

    monkeypatch.setattr("uvicorn.run", run)
    assert main(["serve"]) == 0
    assert started == [("127.0.0.1", 8000, 5)]


@pytest.mark.usefixtures("demo_letters")
def test_only_serve_demo_takes_the_files_of_the_demo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    me_file().parent.mkdir()
    me_file().write_text("mine")
    found: list[str] = []

    async def read_me(app: FastAPI) -> None:
        async with app.state.sources.open_files() as files:
            found.append(files.me.read_text())

    monkeypatch.setattr("uvicorn.run", lambda app, **_: asyncio.run(read_me(app)))
    assert main(["serve"]) == 0
    assert main(["serve", "--demo"]) == 0
    assert found == ["mine", ME_FILE.read_text()]


def test_serve_demo_without_letters_for_a_job_gives_1(
    demo_letters: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capsys
) -> None:
    """It says so at the start, and not when somebody asks for that letter."""
    monkeypatch.setattr("uvicorn.run", None)  # so no server starts by mistake
    letters = json.loads(demo_letters.read_text())
    del letters["10000-0000000003-S"]
    demo_letters.write_text(json.dumps(letters))
    assert main(["serve", "--demo"]) == 1
    _assert_one_error_line(
        capsys,
        "the demo has no letters for 10000-0000000003-S. scripts/record_demo.py "
        "records them",
    )


def test_serve_runs_until_ctrl_c() -> None:
    """The real command, because Ctrl+C and the logs belong to the whole program."""
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    command = Path(sys.executable).with_name("cover-letter")
    with Popen(
        [command, "serve", "--port", str(port)], stdout=PIPE, stderr=PIPE, text=True
    ) as server:
        try:
            answer = _first_answer(f"http://127.0.0.1:{port}/jobs/{REF}")
            letters = httpx.get(f"http://127.0.0.1:{port}/letters", timeout=5.0)
            server.send_signal(signal.SIGINT)
            out, err = server.communicate(timeout=10)
        finally:
            server.kill()  # does nothing if it has ended

    assert server.returncode == 0
    assert answer.status_code == 409  # there is no profile, so nothing asks the BA
    assert out == ""
    assert f'"GET /jobs/{REF} HTTP/1.1" 409' in err
    assert f"WARNING:  {profile_file()}: no profile yet" in err
    # A waiting page asks for the letters all the time, so this has no line.
    assert letters.json() == []
    assert "/letters" not in err
    assert "cover-letter list" not in err


def _first_answer(url: str) -> httpx.Response:
    """Waits until the server has started."""
    for _ in range(100):
        with suppress(httpx.ConnectError):
            return httpx.get(url, timeout=5.0)
        time.sleep(0.1)
    raise AssertionError("the server hasn't started")


@pytest.fixture
def logging_as_before() -> Iterator[None]:
    """uvicorn sets up the logging of the whole program. This takes it back."""
    yield
    for name in ("uvicorn", "uvicorn.access", "cover_letter_agent"):
        logging.getLogger(name).handlers.clear()


@pytest.mark.usefixtures("logging_as_before")
def test_serve_on_a_used_port_gives_1(capsys: Capsys) -> None:
    with socket.create_server(("127.0.0.1", 0)) as other_program:
        port = other_program.getsockname()[1]
        assert main(["serve", "--port", str(port)]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert f"('127.0.0.1', {port})" in err
    assert "already in use" in err


def test_an_unusable_data_folder_gives_1(capsys: Capsys) -> None:
    data_folder().write_text("a file where the folder should be")
    assert main(["list"]) == 1
    _assert_one_error_line(capsys, str(data_folder()))


def test_an_unusable_database_gives_1(capsys: Capsys) -> None:
    runs_db().mkdir(parents=True)
    assert main(["list"]) == 1
    _assert_one_error_line(capsys, str(runs_db()))


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (None, "No such file"),
        (b"", "the file is empty"),
        (b"\xef\xbb\xbf \r\n", "the file is empty"),
        ("Grüße".encode("latin-1"), "not a UTF-8 text file"),
        (b"An: X\nBetreff:\n\nText", "there is no subject after 'Betreff:'"),
    ],
)
def test_an_unusable_file_gives_2_before_the_database_is_opened(
    content: bytes | None, message: str, tmp_path: Path, capsys: Capsys
) -> None:
    file = tmp_path / "letter.txt"
    if content is not None:
        file.write_bytes(content)

    assert main(["edit", "nope", str(file)]) == 2
    _assert_one_error_line(capsys, str(file), message)
    assert not data_folder().exists()


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ([], "COMMAND"),
        (["publish"], "invalid choice: 'publish'"),
        (["draft"], "one of the arguments REF --sample is required"),
        (["draft", REF, "--sample"], "not allowed with argument"),
        (["draft", ""], "REF must not be empty"),
        (["draft", " "], "REF must not be empty"),
        (["approve"], "RUN"),
        (["send-back", "nope", " "], "COMMENT must not be empty"),
        (["serve", "--port", "abc"], "invalid int value: 'abc'"),
        (["serve", "--port", "0"], "PORT must be from 1 to 65535"),
        (["serve", "--port", "65536"], "PORT must be from 1 to 65535"),
    ],
)
def test_wrong_arguments_give_2(
    arguments: list[str], message: str, capsys: Capsys
) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(arguments)
    assert stopped.value.code == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert message in err.splitlines()[-1]
    assert not data_folder().exists()
