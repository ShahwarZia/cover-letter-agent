from importlib.metadata import entry_points
from pathlib import Path

import pytest

from cover_letter_agent.cli import main
from cover_letter_agent.export import with_contact
from cover_letter_agent.inputs.load import load_sample
from cover_letter_agent.paths import data_folder, letters_folder, runs_db

type Capsys = pytest.CaptureFixture[str]

SAMPLE = load_sample()
CONTACT = SAMPLE.me.contact


@pytest.fixture
def run_id(capsys: Capsys) -> str:
    """A new letter that waits for a decision."""
    assert main(["draft"]) == 0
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
    assert main(["draft"]) == 0
    drafted = capsys.readouterr()
    assert main(["list"]) == 0
    listed = capsys.readouterr()

    run_id = listed.out.split()[0]
    assert listed.out == f"{run_id}  version 1  problems: 0\n"
    assert listed.err == ""
    assert SAMPLE.job.title in drafted.out
    assert drafted.err == (
        f"\nrun {run_id}, version 1: waiting for your decision\n"
        f"problems: none\n{_next_commands(run_id)}"
    )
    assert main(["show", run_id]) == 0
    assert capsys.readouterr() == drafted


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
    assert err == f"\nrun {run_id}, version 1: exported to {exported}\n"

    assert main(["list"]) == 0
    assert capsys.readouterr() == ("", "no letter is waiting for a decision\n")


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
        f"\nrun {run_id}, version 2: waiting for your decision\n"
        f"problem: 401 words, more than the limit of 400\n{_next_commands(run_id)}"
    )
    assert main(["list"]) == 0
    assert capsys.readouterr().out == f"{run_id}  version 2  problems: 1\n"


def test_send_back_prints_the_new_draft(run_id: str, capsys: Capsys) -> None:
    assert main(["send-back", run_id, "Bitte kürzer."]) == 0
    out, err = capsys.readouterr()
    assert "Bitte kürzer." in out
    assert _next_commands(run_id) in err
    assert not letters_folder().exists()


@pytest.mark.parametrize(
    "arguments", [["show", "nope"], ["approve", "nope"], ["send-back", "nope", "Text"]]
)
def test_an_unknown_run_gives_1(arguments: list[str], capsys: Capsys) -> None:
    assert main(arguments) == 1
    _assert_one_error_line(capsys, "there is no run 'nope'")


def test_a_second_approval_gives_1(run_id: str, capsys: Capsys) -> None:
    assert main(["approve", run_id]) == 0
    capsys.readouterr()
    assert main(["approve", run_id]) == 1
    _assert_one_error_line(capsys, run_id, "is exported, not waiting")


def test_a_failed_export_gives_1_and_keeps_the_letter(
    run_id: str, letter: str, capsys: Capsys
) -> None:
    letters_folder().write_text("a file where the folder should be")

    assert main(["approve", run_id]) == 1
    _assert_one_error_line(capsys, str(letters_folder()))

    assert main(["show", run_id]) == 0
    out, err = capsys.readouterr()
    assert out == f"{letter}\n"
    assert "unfinished" in err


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
