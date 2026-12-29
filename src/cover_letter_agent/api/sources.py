"""Where the API gets everything from: your files and your model, or the demo.

So only this file knows the difference, and no route has to ask for it.
"""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, nullcontext
from dataclasses import dataclass
from pathlib import Path

from job_match_agent.llm.chat import ChatModel

from cover_letter_agent.api.board import OpenBoard, open_ba
from cover_letter_agent.demo.board import DemoBoard
from cover_letter_agent.demo.files import LETTERS_FILE, ME_FILE
from cover_letter_agent.demo.letters import NoLettersError, load_letters
from cover_letter_agent.demo.reader import RecordedReader
from cover_letter_agent.demo.runs import (
    open_demo_found_jobs,
    open_demo_profile_file,
    open_demo_runs,
)
from cover_letter_agent.demo.writer import RecordedWriter
from cover_letter_agent.events import Report
from cover_letter_agent.found_jobs import FoundJobs
from cover_letter_agent.llm.settings import load_settings
from cover_letter_agent.my_runs import my_model, open_my_runs
from cover_letter_agent.paths import (
    found_jobs_file,
    known_jobs_file,
    me_file,
    profile_file,
)
from cover_letter_agent.workflow.runs import LetterRuns

# Opens the saved runs and closes them again.
type OpenRuns = Callable[[Report], AbstractAsyncContextManager[LetterRuns]]
# Only the demo has something to close in the next two: it deletes its folders.
type OpenFoundJobs = Callable[[], AbstractAsyncContextManager[FoundJobs]]
type OpenProfileFile = Callable[[], AbstractAsyncContextManager[Path]]


@dataclass(frozen=True)
class Sources:
    demo: bool  # only for GET /setup, which tells it to the web app
    open_board: OpenBoard
    # Paths and not what is in the files, because a change in them has to count at once.
    # The web app can save a new profile, so the demo gives a copy of its own file.
    open_profile_file: OpenProfileFile
    me_file: Path
    check_model: Callable[[], object]  # raises SettingsError if no letter can start
    open_runs: OpenRuns  # it also knows who writes the letters
    open_found_jobs: OpenFoundJobs
    pick_reader: Callable[[], ChatModel]  # reads a CV. Raises SettingsError


def my_sources() -> Sources:
    return Sources(
        demo=False,
        open_board=open_ba,
        open_profile_file=lambda: nullcontext(profile_file()),
        me_file=me_file(),
        check_model=load_settings,
        open_runs=open_my_runs,
        open_found_jobs=lambda: nullcontext(
            FoundJobs(found_jobs_file(), known_jobs_file())
        ),
        # Nobody shows these events. If no model answers, the error names each one.
        pick_reader=lambda: my_model(lambda event: None),
    )


def demo_sources() -> Sources:
    """Touches none of your files. Raises ``NoLettersError``."""
    board = DemoBoard()
    letters = load_letters(LETTERS_FILE)
    if missing := [ref for ref in board.refs if ref not in letters]:
        raise NoLettersError(missing)
    return Sources(
        demo=True,
        open_board=lambda: nullcontext(board),
        open_profile_file=open_demo_profile_file,
        me_file=ME_FILE,
        check_model=lambda: None,  # nothing here asks a model
        open_runs=lambda report: open_demo_runs(
            lambda job: RecordedWriter(letters[job.ref]), report
        ),
        open_found_jobs=open_demo_found_jobs,
        pick_reader=RecordedReader,
    )
