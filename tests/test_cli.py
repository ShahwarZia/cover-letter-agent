from collections.abc import Callable
from importlib.metadata import entry_points
from pathlib import Path
from typing import Self

import pytest
from jobsuche_client import JobDetails, JobsucheError

from cover_letter_agent.cli import main
from cover_letter_agent.export import with_contact
from cover_letter_agent.inputs.load import SAMPLES, load_sample
from cover_letter_agent.paths import (
    data_folder,
    letters_folder,
    me_file,
    profile_file,
    runs_db,
)
from cover_letter_agent.writer import LetterRequest, WriterError

type Capsys = pytest.CaptureFixture[str]

SAMPLE = load_sample()
CONTACT = SAMPLE.me.contact
JOB = f"{SAMPLE.job.title}, {SAMPLE.job.employer}"
REF = "10000-1234567890-S"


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


@pytest.fixture
def my_files() -> None:
    """A profile and a me.toml that differ from the samples."""
    for sample, file, old, new in [
        ("profile.json", profile_file(), "Vue 3", "Svelte"),
        ("me.toml", me_file(), "Mara", "Kim"),
    ]:
        text = (SAMPLES / sample).read_text(encoding="utf-8")
        file.parent.mkdir()
        file.write_text(text.replace(old, new), encoding="utf-8")


@pytest.fixture
def run_id(capsys: Capsys) -> str:
    """A new letter that waits for a decision."""
    assert main(["draft", "--sample"]) == 0
    assert main(["list"]) == 0
    last_line = capsys.readouterr().out.splitlines()[-1]
    return last_line.split()[0]


@pytest.fixture
def letter(run_id: str, capsys: Capsys) -> str:
    """The text of that letter."""
    assert main(["show", run_id]) == 0
    return capsys.readouterr().out.removesuffix("\n")


def _next_commands(run_id: str) -> str:
    return (
        "next:\n"
        f"  cover-letter approve {run_id}\n"
        f"  cover-letter edit {run_id} FILE\n"
        f'  cover-letter send-back {run_id} "COMMENT"\n'
    )


def _let_the_writer_raise(patch: pytest.MonkeyPatch, error: Exception) -> None:
    class Writer:
        async def write(self, request: LetterRequest) -> str:
            raise error

    patch.setattr("cover_letter_agent.cli.FakeWriter", Writer)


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
    assert SAMPLE.job.title in drafted.out
    assert drafted.err == (
        f"\nrun {run_id}, version 1: waiting for your decision\n"
        f"job: {JOB}\nproblems: none\n{_next_commands(run_id)}"
    )
    assert main(["show", run_id]) == 0
    assert capsys.readouterr() == drafted


@pytest.mark.usefixtures("my_files")
def test_draft_takes_a_real_ad_and_my_files(capsys: Capsys) -> None:
    assert main(["draft", f" {REF} "]) == 0
    out, err = capsys.readouterr()
    assert "Backend-Entwickler (m/w/d)" in out
    assert "Svelte" in out
    assert "\njob: Backend-Entwickler (m/w/d), Muster AG\n" in err

    assert main(["list"]) == 0
    run_id = capsys.readouterr().out.split()[0]
    assert main(["approve", run_id]) == 0
    exported = letters_folder() / f"{run_id}.txt"
    assert exported.read_text(encoding="utf-8").startswith("Kim Beispiel\n")


def _change(file: Path, old: str, new: str) -> None:
    text = file.read_text(encoding="utf-8")
    assert old in text
    file.write_text(text.replace(old, new), encoding="utf-8")


@pytest.mark.usefixtures("my_files")
def test_decisions_use_my_files_as_they_are_now(capsys: Capsys) -> None:
    assert main(["draft", REF]) == 0
    assert main(["list"]) == 0
    run_id = capsys.readouterr().out.splitlines()[-1].split()[0]

    _change(profile_file(), "Svelte", "Angular")
    _change(me_file(), "Von 2022 bis 2025", "Seit 2022")
    assert main(["send-back", run_id, "Bitte kürzer."]) == 0
    sent_back = capsys.readouterr()
    assert "Angular" in sent_back.out
    assert "Seit 2022" in sent_back.out
    assert "\nchanged and loaded again: profile, me.toml\n" in sent_back.err
    assert main(["show", run_id]) == 0
    assert capsys.readouterr() == sent_back

    _change(me_file(), "030 23125001", "")
    assert main(["approve", run_id]) == 1
    _assert_one_error_line(capsys, "contact.phone: is empty")

    _change(me_file(), 'phone = ""', 'phone = "030 23125999"')
    exported = letters_folder() / f"{run_id}.txt"
    assert main(["approve", run_id]) == 0
    assert capsys.readouterr() == (
        f"{exported}\n",
        "changed and loaded again: me.toml\n",
    )
    assert "030 23125999" in exported.read_text(encoding="utf-8")


@pytest.mark.usefixtures("my_files")
def test_a_sample_never_gets_my_files(run_id: str, capsys: Capsys) -> None:
    assert main(["send-back", run_id, "Bitte kürzer."]) == 0
    out, err = capsys.readouterr()
    assert "Svelte" not in out
    assert "changed" not in err
    assert main(["approve", run_id]) == 0
    exported = letters_folder() / f"{run_id}.txt"
    assert exported.read_text(encoding="utf-8").startswith("Mara Beispiel\n")


@pytest.mark.usefixtures("my_files")
def test_a_wrong_ref_gives_1_and_saves_no_run(capsys: Capsys) -> None:
    assert main(["draft", "10000-0"]) == 1
    _assert_one_error_line(capsys, "there is no job ad '10000-0'")
    assert not runs_db().exists()


@pytest.mark.usefixtures("my_files")
@pytest.mark.parametrize(
    ("file", "problem"),
    [
        (profile_file, "no profile yet, save one with job-match-mcp first"),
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
    exported = letters_folder() / f"{run_id}.txt"
    assert not letters_folder().exists()

    assert main(["approve", run_id]) == 0
    assert capsys.readouterr() == (f"{exported}\n", "")
    assert exported.read_text(encoding="utf-8") == with_contact(CONTACT, letter)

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
    assert capsys.readouterr().out == f"{letter}\n"
    assert main(["approve", run_id]) == 0
    exported = letters_folder() / f"{run_id}.txt"
    assert exported.read_text(encoding="utf-8") == with_contact(CONTACT, letter)


def test_edit_takes_a_file_from_a_windows_editor(
    run_id: str, tmp_path: Path, capsys: Capsys
) -> None:
    file = tmp_path / "letter.txt"
    file.write_bytes(b"\xef\xbb\xbf" + "Guten Tag,\r\nschöne Grüße\r\n".encode())

    assert main(["edit", run_id, str(file)]) == 0
    assert capsys.readouterr().out == "Guten Tag,\nschöne Grüße\n"
    assert not letters_folder().exists()

    assert main(["approve", run_id]) == 0
    exported = letters_folder() / f"{run_id}.txt"
    text = with_contact(CONTACT, "Guten Tag,\nschöne Grüße")
    assert exported.read_bytes() == text.encode()


def test_edit_prints_the_problems_and_what_comes_next(
    run_id: str, tmp_path: Path, capsys: Capsys
) -> None:
    file = tmp_path / "letter.txt"
    file.write_text("Wort " * 401, encoding="utf-8")

    assert main(["edit", run_id, str(file)]) == 0
    assert capsys.readouterr().err == (
        f"\nrun {run_id}, version 2: waiting for your decision\njob: {JOB}\n"
        f"problem: 401 words, more than the limit of 400\n{_next_commands(run_id)}"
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
    exported = letters_folder() / f"{run_id}.txt"
    assert main(["retry", run_id]) == 0
    assert capsys.readouterr() == (f"{exported}\n", "")
    assert exported.read_text(encoding="utf-8") == with_contact(CONTACT, letter)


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
    exported = letters_folder() / f"{run_id}.txt"
    assert exported.read_text(encoding="utf-8") == with_contact(CONTACT, letter)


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
