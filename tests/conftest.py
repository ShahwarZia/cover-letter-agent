import os
from pathlib import Path

import pytest

from cover_letter_agent.inputs.load import SAMPLES
from cover_letter_agent.paths import me_file, profile_file


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def nothing_real(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """For every test, so that none touches the real letters or the real ``.env``.

    That file is in the repo folder, where the tests start.
    """
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.upper().startswith("LLM_"):
            monkeypatch.delenv(name)


@pytest.fixture
def sample_files(nothing_real: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """All that a letter needs from me, with the fictional person's data in it.

    No service has the model in these settings.
    """
    for file in (profile_file(), me_file()):
        file.parent.mkdir()
        (SAMPLES / file.name).copy(file)
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example/v1")
    monkeypatch.setenv("LLM_MODEL", "first")
    monkeypatch.setenv("LLM_API_KEY", "xq7-Zw93")
