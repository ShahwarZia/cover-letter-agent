import traceback
from pathlib import Path

import pytest

from cover_letter_agent.llm.settings import (
    NoSettingsError,
    SettingsError,
    load_settings,
)

EXAMPLE = Path(__file__).parents[1] / ".env.example"


@pytest.fixture
def env_file(tmp_path: Path) -> Path:
    """``.env`` in the current folder. It doesn't exist yet."""
    return tmp_path / ".env"


def test_without_settings_the_error_says_what_to_do(env_file: Path) -> None:
    """Also shows that no test finds the real settings."""
    with pytest.raises(NoSettingsError) as caught:
        load_settings()
    assert str(caught.value) == (
        "LLM_BASE_URL: Field required; LLM_MODEL: Field required; "
        f"LLM_API_KEY: Field required. Copy .env.example to {env_file} and fill it in"
    )


def test_a_copy_of_the_example_only_lacks_the_key(env_file: Path) -> None:
    example = EXAMPLE.read_text(encoding="utf-8")
    env_file.write_text(example, encoding="utf-8")
    with pytest.raises(SettingsError, match="^LLM_API_KEY: Field required. Copy"):
        load_settings()

    env_file.write_text(f"{example.rstrip()}my-key\n", encoding="utf-8")
    settings = load_settings()
    assert settings.base_url.host == "generativelanguage.googleapis.com"
    assert settings.models == ("gemini-3.6-flash", "gemini-3.5-flash-lite")
    assert settings.api_key.get_secret_value() == "my-key"
    assert "my-key" not in repr(settings)


def test_the_environment_comes_before_a_file_from_a_windows_editor(
    env_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file.write_bytes(
        b"\xef\xbb\xbfLLM_BASE_URL=https://llm.example/v1\r\n"
        b"LLM_MODEL=from-the-file\r\nLLM_API_KEY=from-the-file\r\nOTHER=1\r\n"
    )
    monkeypatch.setenv("LLM_MODEL", " first , second,")
    monkeypatch.setenv("LLM_API_KEY", "my-key\r")

    settings = load_settings()
    assert str(settings.base_url) == "https://llm.example/v1"
    assert settings.models == ("first", "second")
    assert settings.api_key.get_secret_value() == "my-key"


@pytest.mark.parametrize(
    ("name", "value", "problem"),
    [
        (
            "LLM_BASE_URL",
            "my-key.example/v1",
            "Input should be a valid URL, relative URL without a base",
        ),
        (
            "LLM_MODEL",
            " , ",
            "Tuple should have at least 1 item after validation, not 0",
        ),
    ],
)
def test_an_error_names_the_setting_but_no_value(
    name: str, value: str, problem: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example/v1")
    monkeypatch.setenv("LLM_MODEL", "first")
    monkeypatch.setenv("LLM_API_KEY", "my-key")
    monkeypatch.setenv(name, value)

    with pytest.raises(SettingsError) as caught:
        load_settings()
    assert str(caught.value) == f"{name}: {problem}"
    # Not even a traceback shows a value.
    assert "my-key" not in "".join(traceback.format_exception(caught.value))
