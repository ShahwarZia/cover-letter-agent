from pathlib import Path

import pytest

from cover_letter_agent.paths import data_folder, letters_folder, runs_db


def test_the_data_folder_is_in_xdg_data_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With other names, the runs and letters saved so far would not be found."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    folder = tmp_path / "data" / "cover-letter-agent"
    assert data_folder() == folder
    assert runs_db() == folder / "runs.db"
    assert letters_folder() == folder / "letters"


@pytest.mark.parametrize("value", [None, "", "data"])
def test_without_an_absolute_xdg_data_home_it_is_in_the_home_folder(
    value: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    if value is None:
        monkeypatch.delenv("XDG_DATA_HOME")
    else:
        monkeypatch.setenv("XDG_DATA_HOME", value)
    assert data_folder() == tmp_path / ".local" / "share" / "cover-letter-agent"
