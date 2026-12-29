from pathlib import Path

import pytest

from cover_letter_agent.paths import (
    career_file,
    data_folder,
    found_jobs_file,
    interview_file,
    known_jobs_file,
    letters_folder,
    me_file,
    profile_file,
    runs_db,
    signature_file,
)


def test_the_files_are_in_xdg_data_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With other names, the files saved so far would not be found."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    folder = tmp_path / "data" / "cover-letter-agent"
    assert data_folder() == folder
    assert runs_db() == folder / "runs.db"
    assert letters_folder() == folder / "letters"
    assert found_jobs_file() == folder / "found-jobs.json"
    assert known_jobs_file() == folder / "known-jobs.json"
    assert career_file() == folder / "career.json"
    assert interview_file() == folder / "interview.json"
    assert me_file() == folder / "me.toml"
    assert signature_file() == folder / "signature.png"
    # job-match-mcp picks this name.
    assert profile_file() == tmp_path / "data" / "job-match-mcp" / "profile.json"


@pytest.mark.parametrize("value", [None, "", "data"])
def test_without_an_absolute_xdg_data_home_they_are_in_the_home_folder(
    value: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    if value is None:
        monkeypatch.delenv("XDG_DATA_HOME")
    else:
        monkeypatch.setenv("XDG_DATA_HOME", value)
    share = tmp_path / ".local" / "share"
    assert data_folder() == share / "cover-letter-agent"
    assert profile_file() == share / "job-match-mcp" / "profile.json"
