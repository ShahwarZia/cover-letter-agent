"""``cover-letter``: draft a letter, review it, export it once it is approved.

``cover-letter draft`` drafts a letter, ``list`` shows the runs that wait for a
decision and ``show RUN`` prints a letter again. A review ends in one of three
ways: ``approve RUN`` exports the letter, ``edit RUN FILE`` replaces it with your
own text, and ``send-back RUN COMMENT`` asks for a new draft. After the last two
you review the letter again.

The result goes to stdout: the letter, the list, or the path of the exported
file. Everything else goes to stderr, so ``cover-letter show RUN > letter.txt``
gives a clean file to edit. ``output.py`` writes the texts.

Exit codes: 0 success, 1 the run can't take the command or the data folder can't
be used, 2 usage error (arguments, a missing or empty file).
"""

import argparse
import asyncio
import sqlite3
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from cover_letter_agent.inputs.load import load_sample
from cover_letter_agent.output import format_list, format_status
from cover_letter_agent.paths import letters_folder, runs_db
from cover_letter_agent.workflow.runs import (
    Letter,
    NotWaitingError,
    UnknownRunError,
    open_runs,
)
from cover_letter_agent.workflow.state import Decision
from cover_letter_agent.writer import FakeWriter

EXIT_OK = 0
EXIT_RUNTIME = 1
EXIT_USAGE = 2


@dataclass(frozen=True)
class DraftArgs:
    pass


@dataclass(frozen=True)
class ListArgs:
    pass


@dataclass(frozen=True)
class ShowArgs:
    run_id: str


@dataclass(frozen=True)
class DecideArgs:
    """``approve``, ``edit`` or ``send-back``."""

    run_id: str
    decision: Decision


type Args = DraftArgs | ListArgs | ShowArgs | DecideArgs


class LetterFileError(Exception):
    """The FILE of ``edit`` can't be used."""


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point of ``cover-letter``. Returns the exit code."""
    try:
        args = parse_args(argv)  # exits with 2 on argument errors
    except LetterFileError as exc:
        _error(str(exc))
        return EXIT_USAGE
    try:
        asyncio.run(_run(args))
    except (UnknownRunError, NotWaitingError, OSError) as exc:
        _error(str(exc))
        return EXIT_RUNTIME
    except sqlite3.Error as exc:
        _error(f"{runs_db()}: {exc}")
        return EXIT_RUNTIME
    return EXIT_OK


def parse_args(argv: Sequence[str] | None) -> Args:
    """Also reads the FILE of ``edit``, and raises ``LetterFileError``."""
    parser = argparse.ArgumentParser(
        prog="cover-letter",
        description=(
            "Draft a cover letter, review it and export it. Nothing is exported "
            "before you approve it."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    commands.add_parser("draft", help="draft a letter")
    commands.add_parser("list", help="list the runs that wait for your decision")
    show = commands.add_parser("show", help="print a letter")
    approve = commands.add_parser("approve", help="export the letter")
    edit = commands.add_parser(
        "edit",
        help="replace the letter with your own text",
        description=(
            "Replace the letter with your own text. Start from "
            "'cover-letter show RUN > letter.txt'. Leave out your name and address: "
            "the export adds them. An edit is not an approval: you review the new "
            "text again."
        ),
    )
    send_back = commands.add_parser(
        "send-back", help="ask for a new draft and say what to change"
    )
    for command in (show, approve, edit, send_back):
        command.add_argument(
            "run_id", metavar="RUN", help="ID of the run, see 'cover-letter list'"
        )
    edit.add_argument("file", metavar="FILE", type=Path, help="your text, in UTF-8")
    send_back.add_argument(
        "comment", metavar="COMMENT", help="what to change, in quotes"
    )

    namespace = parser.parse_args(argv)
    if namespace.command == "draft":
        return DraftArgs()
    if namespace.command == "list":
        return ListArgs()
    if namespace.command == "show":
        return ShowArgs(namespace.run_id)
    if namespace.command == "approve":
        return DecideArgs(namespace.run_id, Decision(action="approve"))
    if namespace.command == "edit":
        text = _read_letter(namespace.file)
        return DecideArgs(namespace.run_id, Decision(action="edit", text=text))
    if not namespace.comment.strip():
        send_back.error("COMMENT must not be empty")
    decision = Decision(action="send_back", text=namespace.comment)
    return DecideArgs(namespace.run_id, decision)


def _read_letter(file: Path) -> str:
    try:
        # utf-8-sig drops the BOM that some Windows editors add, and read_text
        # turns their \r\n into \n.
        text = file.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise LetterFileError(f"{file}: {exc.strerror}") from exc
    except UnicodeDecodeError as exc:
        raise LetterFileError(f"{file}: not a UTF-8 text file") from exc
    # show ends the letter with a newline that doesn't belong to it.
    text = text.rstrip()
    if not text:
        raise LetterFileError(f"{file}: the file is empty")
    return text


async def _run(args: Args) -> None:
    async with open_runs(runs_db(), letters_folder(), FakeWriter()) as runs:
        if isinstance(args, DraftArgs):
            _print_letter(await runs.start(load_sample()))
        elif isinstance(args, ListArgs):
            _print_list(await runs.waiting())
        elif isinstance(args, ShowArgs):
            _print_letter(await runs.get(args.run_id))
        else:
            letter = await runs.decide(args.run_id, args.decision)
            if letter.status == "exported":
                print(letter.path)
            else:
                _print_letter(letter)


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
