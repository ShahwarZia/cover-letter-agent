"""``cover-letter``: draft a letter, review it, export it once it is approved.

``cover-letter draft REF`` drafts a letter for a job ad of the BA, from your
profile and your ``me.toml``. ``draft --sample`` uses a fictional person and ad
instead. ``list`` shows the runs that wait for a decision and ``show RUN`` prints
a letter again. A review ends in one of three ways: ``approve RUN`` exports the
letter, ``edit RUN FILE`` replaces it with your own text, and ``send-back RUN
COMMENT`` asks for a new draft. After the last two you review the letter again.

The result goes to stdout: the letter, the list, or the path of the exported
file. Everything else goes to stderr, so ``cover-letter show RUN > letter.txt``
gives a clean file to edit. ``arguments.py`` reads the command line, and
``output.py`` writes the texts.

Exit codes: 0 success, 1 the job ad, your profile or your ``me.toml`` can't be
used, the run can't take the command or the data folder can't be used, 2 usage
error (arguments, a missing or empty FILE).
"""

import asyncio
import sqlite3
import sys
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager

from job_match_agent.profile import ProfileError
from jobsuche_client import JobsucheClient

from cover_letter_agent.arguments import (
    Args,
    DraftArgs,
    LetterFileError,
    ListArgs,
    ShowArgs,
    parse_args,
)
from cover_letter_agent.inputs.job import JobError
from cover_letter_agent.inputs.load import load_inputs, load_sample
from cover_letter_agent.inputs.me import MeError
from cover_letter_agent.output import format_list, format_status
from cover_letter_agent.paths import letters_folder, me_file, profile_file, runs_db
from cover_letter_agent.workflow.runs import (
    Letter,
    LetterRuns,
    NotWaitingError,
    UnknownRunError,
    open_runs,
)
from cover_letter_agent.writer import FakeWriter

EXIT_OK = 0
EXIT_RUNTIME = 1
EXIT_USAGE = 2


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point of ``cover-letter``. Returns the exit code."""
    try:
        args = parse_args(argv)  # exits with 2 on argument errors
    except LetterFileError as exc:
        _error(str(exc))
        return EXIT_USAGE
    try:
        asyncio.run(_run(args))
    except UnknownRunError as exc:
        _error(f"{exc}, see 'cover-letter list'")
        return EXIT_RUNTIME
    except (JobError, MeError, ProfileError, NotWaitingError, OSError) as exc:
        _error(str(exc))
        return EXIT_RUNTIME
    except sqlite3.Error as exc:
        _error(f"{runs_db()}: {exc}")
        return EXIT_RUNTIME
    return EXIT_OK


async def _run(args: Args) -> None:
    if isinstance(args, DraftArgs):
        await _draft(args.ref)
        return
    async with _open_runs() as runs:
        if isinstance(args, ListArgs):
            _print_list(await runs.waiting())
        elif isinstance(args, ShowArgs):
            _print_letter(await runs.get(args.run_id))
        else:
            letter = await runs.decide(args.run_id, args.decision)
            if letter.status == "exported":
                print(letter.path)
            else:
                _print_letter(letter)


async def _draft(ref: str | None) -> None:
    """Loads the inputs first, so that an error doesn't even create ``runs.db``."""
    if ref is None:
        inputs = load_sample()
    else:
        async with JobsucheClient(timeout=10.0, max_retries=1) as client:
            inputs = await load_inputs(ref, client, profile_file(), me_file())
    async with _open_runs() as runs:
        _print_letter(await runs.start(inputs))


def _open_runs() -> AbstractAsyncContextManager[LetterRuns]:
    return open_runs(runs_db(), letters_folder(), FakeWriter())


def _print_letter(letter: Letter) -> None:
    # flush keeps the letter first when both streams go to the same place.
    print(letter.text, flush=True)
    print(f"\n{format_status(letter)}", file=sys.stderr)


def _print_list(letters: Sequence[Letter]) -> None:
    if letters:
        print(format_list(letters))
    else:
        print("no letter is waiting for a decision", file=sys.stderr)


def _error(message: str) -> None:
    print(f"cover-letter: error: {message}", file=sys.stderr)
