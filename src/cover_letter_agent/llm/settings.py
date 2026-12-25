"""The ``LLM_...`` settings: which service and which models write the letters."""

from pathlib import Path
from typing import Annotated

from job_match_agent.schema import compact_errors
from pydantic import BeforeValidator, Field, HttpUrl, SecretStr, ValidationError
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ENV_FILE = Path(".env")  # in the current folder


def _split(names: str) -> list[str]:
    return [name.strip() for name in names.split(",") if name.strip()]


class LlmSettings(BaseSettings):
    """From the environment or from ``.env``. The environment comes first."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_ignore_empty=True,  # an empty value counts as missing
        extra="ignore",  # other settings in .env are fine
        str_strip_whitespace=True,  # HTTP forbids a line end in the key
    )

    base_url: HttpUrl = Field(validation_alias="LLM_BASE_URL")
    # Without NoDecode the names would have to be a JSON list.
    models: Annotated[tuple[str, ...], NoDecode, BeforeValidator(_split)] = Field(
        validation_alias="LLM_MODEL", min_length=1
    )
    api_key: SecretStr = Field(validation_alias="LLM_API_KEY")


class SettingsError(Exception):
    """A setting is missing or wrong. The message never holds its value."""


def load_settings() -> LlmSettings:
    """Raises ``SettingsError``.

    "from None", because the text of a ``ValidationError`` quotes the values, and a
    traceback would show it.
    """
    try:
        return LlmSettings()
    except ValidationError as exc:
        problem = compact_errors(exc)
        if any(error["type"] == "missing" for error in exc.errors()):
            problem += f". Copy .env.example to {ENV_FILE.absolute()} and fill it in"
        raise SettingsError(problem) from None
