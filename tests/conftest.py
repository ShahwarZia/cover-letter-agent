from pathlib import Path

import pytest


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def data_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """For every test, so that none touches the real letters."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
