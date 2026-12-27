"""``cover-letter``: draft a letter, review it, export it once it is approved.

``cover-letter draft REF`` lets a model draft a letter for a job ad of the BA, from
your ``me.toml`` and the languages in your profile. ``.env`` says which model. The
code compares the letter with your facts, and if it finds problems, the model gets
one try to correct them.
``draft --sample`` uses a fictional person and ad instead, and no model. ``list``
shows the letters that are not exported yet and ``show RUN`` prints a letter again.
A review shows the whole letter: the company, the subject and the text. It ends in
one of three ways: ``approve RUN`` exports the letter as a PDF, ``edit RUN FILE``
changes any part of it, and ``send-back RUN COMMENT`` asks for a new text. After the
last two you review the letter again.
All three use your profile and your ``me.toml`` as they are now. If there is a
``signature.png`` next to ``me.toml``, the PDF has it above your name.
If a step fails or you press Ctrl+C, ``retry RUN`` goes on at that step, or you
decide on the last letter instead. If you haven't reviewed all of that letter yet,
``approve`` shows it to you and exports nothing. The next ``approve`` exports it.
``discard RUN`` deletes a run for good.

``serve`` starts the API for the web app. It runs until you press Ctrl+C. With
``--demo`` it uses a fictional person, fictional jobs and recorded letters instead of
your files and your model.

The result goes to stdout: the letter, the list, or the path of the PDF. Everything
else goes to stderr, so ``cover-letter show RUN > letter.txt`` gives a clean file to
edit. ``arguments.py`` reads the command line, and ``output.py`` writes the texts.

Exit codes: 0 success, 1 the job ad, your profile, your ``me.toml`` or the settings
for the model can't be used, a step failed, the run can't take the command, the
letter isn't reviewed yet, the data folder can't be used or the API can't start, 2
usage error (arguments, a missing or empty FILE), 130 stopped with Ctrl+C. After
``serve``, Ctrl+C gives 0, because that is how it always ends.
"""

import asyncio
import sqlite3
import sys
from collections.abc import Sequence

from job_match_agent.profile import ProfileError
from jobsuche_client import JobsucheClient

from cover_letter_agent.arguments import (
    DiscardArgs,
    DraftArgs,
    LetterArgs,
    LetterFileError,
    ListArgs,
    RetryArgs,
    ServeArgs,
    ShowArgs,
    parse_args,
)
from cover_letter_agent.demo.letters import NoLettersError
from cover_letter_agent.events import Event
from cover_letter_agent.inputs.job import JobError
from cover_letter_agent.inputs.load import load_inputs, load_sample
from cover_letter_agent.inputs.me import MeError
from cover_letter_agent.llm.settings import SettingsError, load_settings
from cover_letter_agent.my_runs import open_my_runs
from cover_letter_agent.output import (
    format_changed,
    format_event,
    format_letter,
    format_list,
    format_status,
)
from cover_letter_agent.paths import me_file, profile_file, runs_db
from cover_letter_agent.workflow.runs import (
    ContactDetailsError,
    DataFolderError,
    Letter,
    NoDecisionError,
    NothingToRetryError,
    NotReviewedError,
    StepError,
    UnknownRunError,
)

EXIT_OK = 0
EXIT_RUNTIME = 1
EXIT_USAGE = 2
EXIT_STOPPED = 130  # what a shell reports for a program that Ctrl+C has ended


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point of ``cover-letter``. Returns the exit code."""
    try:
        args = parse_args(argv)  # exits with 2 on argument errors
    except LetterFileError as exc:
        _error(str(exc))
        return EXIT_USAGE
    if isinstance(args, ServeArgs):
        return _serve(args)
    try:
        asyncio.run(_run(args))
    except UnknownRunError as exc:
        _error(f"{exc}, see 'cover-letter list'")
        return EXIT_RUNTIME
    except StepError as exc:
        _error(str(exc))
        _print_status(exc.letter)
        return EXIT_RUNTIME
    except NotReviewedError as exc:
        _error(str(exc))
        _print_letter(exc.letter)
        return EXIT_RUNTIME
    # Not a bug, so no traceback. Each finished step is already saved.
    except KeyboardInterrupt:
        print("stopped, 'cover-letter list' shows what is saved", file=sys.stderr)
        return EXIT_STOPPED
    # No OSError here: it would hide a bug in a writer, for example a
    # TimeoutError, behind an error line without a reason.
    except (
        ContactDetailsError,
        DataFolderError,
        JobError,
        MeError,
        NoDecisionError,
        NothingToRetryError,
        ProfileError,
        SettingsError,
    ) as exc:
        _error(str(exc))
        return EXIT_RUNTIME
    except sqlite3.Error as exc:
        _error(f"{runs_db()}: {exc}")
        return EXIT_RUNTIME
    return EXIT_OK


def _serve(args: ServeArgs) -> int:
    """Not a part of ``_run``: uvicorn starts an event loop of its own.

    It also handles Ctrl+C itself. So this ends with 0, and there is nothing to say
    about saved letters.
    """
    # Not at the top: loading FastAPI takes 0.3 s, and no other command needs it.
    from cover_letter_agent.api.server import serve
    from cover_letter_agent.api.sources import demo_sources, my_sources

    try:
        serve(args.port, demo_sources() if args.demo else my_sources())
    except NoLettersError as exc:
        _error(str(exc))
        return EXIT_RUNTIME
    except SystemExit:
        # uvicorn would end with 3. It has already said why, for example that another
        # program uses the port.
        return EXIT_RUNTIME
    return EXIT_OK


async def _run(args: LetterArgs) -> None:
    if isinstance(args, DraftArgs):
        await _draft(args.ref)
        return
    async with open_my_runs(_report) as runs:
        if isinstance(args, ListArgs):
            _print_list(await runs.pending())
        elif isinstance(args, ShowArgs):
            _print_letter(await runs.get(args.run_id))
        elif isinstance(args, RetryArgs):
            _print_result(await runs.retry(args.run_id))
        elif isinstance(args, DiscardArgs):
            await runs.discard(args.run_id)
            print(f"run {args.run_id} is deleted", file=sys.stderr)
        else:
            _print_result(await runs.decide(args.run_id, args.decision))


async def _draft(ref: str | None) -> None:
    """Loads the inputs first, so that an error doesn't even create ``runs.db``."""
    if ref is None:
        inputs = load_sample()
    else:
        load_settings()  # only for its error, before anything else is loaded
        async with JobsucheClient(timeout=10.0, max_retries=1) as client:
            inputs = await load_inputs(ref, client, profile_file(), me_file())
    async with open_my_runs(_report) as runs:
        _print_letter(await runs.start(inputs))


def _report(event: Event) -> None:
    print(format_event(event), file=sys.stderr)


def _print_result(letter: Letter) -> None:
    """The path after an export, otherwise the letter to review."""
    if letter.status == "exported":
        print(letter.path, flush=True)
        if letter.changed:
            print(format_changed(letter), file=sys.stderr)
    else:
        _print_letter(letter)


def _print_letter(letter: Letter) -> None:
    # flush keeps the letter first when both streams go to the same place.
    print(format_letter(letter), flush=True)
    _print_status(letter)


def _print_status(letter: Letter) -> None:
    print(f"\n{format_status(letter)}", file=sys.stderr)


def _print_list(letters: Sequence[Letter]) -> None:
    if letters:
        print(format_list(letters))
    else:
        print("no letter is left to export", file=sys.stderr)


def _error(message: str) -> None:
    print(f"cover-letter: error: {message}", file=sys.stderr)
