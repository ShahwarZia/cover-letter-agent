"""Opens your saved runs with your files, your model and your signature.

The terminal and the API both use it, so both write and export a letter in the same way.
"""

from contextlib import AbstractAsyncContextManager
from pathlib import Path

from cover_letter_agent.events import Report
from cover_letter_agent.export.signature import find_signature
from cover_letter_agent.inputs.job import Job
from cover_letter_agent.inputs.load import SAMPLE_REF, Inputs, refresh_inputs
from cover_letter_agent.llm.client import OpenAIChat
from cover_letter_agent.llm.settings import load_settings
from cover_letter_agent.paths import (
    letters_folder,
    me_file,
    profile_file,
    runs_db,
    signature_file,
)
from cover_letter_agent.workflow.runs import LetterRuns, open_runs
from cover_letter_agent.writer.fake import FakeWriter
from cover_letter_agent.writer.model import ModelWriter
from cover_letter_agent.writer.types import Writer


def open_my_runs(report: Report) -> AbstractAsyncContextManager[LetterRuns]:
    """``report`` gets what happens while a letter is written.

    Raises ``DataFolderError``.
    """

    def pick_writer(job: Job) -> Writer:
        """The fake for a sample run, which stays offline. Otherwise a model.

        Raises ``SettingsError``. Loads the settings only here, so that all that needs
        no writer also works without them.
        """
        return FakeWriter() if job.ref == SAMPLE_REF else my_writer(report)

    return open_runs(
        runs_db(), letters_folder(), pick_writer, _pick_signature, _refresh, report
    )


def my_writer(report: Report) -> Writer:
    """Raises ``SettingsError``."""
    return ModelWriter(my_model(report))


def my_model(report: Report) -> OpenAIChat:
    """The model from your settings, for a letter or for a CV.

    Raises ``SettingsError``.
    """
    settings = load_settings()
    return OpenAIChat(
        base_url=str(settings.base_url),
        models=settings.models,
        api_key=settings.api_key,
        report=report,
    )


def _pick_signature(job: Job) -> Path | None:
    """None for a sample run: the fictional person never gets your signature."""
    return None if job.ref == SAMPLE_REF else find_signature(signature_file())


def _refresh(inputs: Inputs) -> Inputs:
    return refresh_inputs(inputs, profile_file(), me_file())
