"""The command line of ``cover-letter``: its commands and their arguments."""

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from cover_letter_agent.heading import RECIPIENT, SUBJECT, split_heading
from cover_letter_agent.workflow.state import Decision

DEFAULT_PORT = 8000
MAX_PORT = 65_535


@dataclass(frozen=True)
class DraftArgs:
    ref: str | None  # None: --sample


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


@dataclass(frozen=True)
class RetryArgs:
    run_id: str


@dataclass(frozen=True)
class DiscardArgs:
    run_id: str


@dataclass(frozen=True)
class ServeArgs:
    port: int
    demo: bool


type LetterArgs = DraftArgs | ListArgs | ShowArgs | DecideArgs | RetryArgs | DiscardArgs
type Args = LetterArgs | ServeArgs


class LetterFileError(Exception):
    """The FILE of ``edit`` can't be used."""


def parse_args(argv: Sequence[str] | None) -> Args:
    """Also reads the FILE of ``edit``, and raises ``LetterFileError``."""
    parser = argparse.ArgumentParser(
        prog="cover-letter",
        description=(
            "Draft a cover letter, review it and export it as a PDF. Nothing is "
            "exported before you approve it."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    draft = commands.add_parser(
        "draft",
        help="draft a letter for a job ad",
        description=(
            "Let a model draft a letter for a job ad of the BA, from your me.toml "
            "and the languages in your profile. The settings for the model are in "
            ".env, see .env.example. If one of these can't be used, no run is saved."
        ),
    )
    job = draft.add_mutually_exclusive_group(required=True)
    # nargs="?", because argparse takes no other positional in such a group.
    job.add_argument(
        "ref", metavar="REF", nargs="?", help="the BA's reference number of the job ad"
    )
    job.add_argument(
        "--sample",
        action="store_true",
        help="use a fictional person and ad: no model, no network, none of your files",
    )
    commands.add_parser("list", help="list the letters that are not exported yet")
    show = commands.add_parser("show", help="print a letter")
    approve = commands.add_parser(
        "approve",
        help="export the letter as a PDF",
        description=(
            "Export the letter as a PDF, as the review shows it. Only your contact "
            "details from me.toml, today's date and your signature are added. The "
            "signature is the picture signature.png next to me.toml. Without it, the "
            "space above your name stays empty."
        ),
    )
    edit = commands.add_parser(
        "edit",
        help="change the company, the subject or the text",
        description=(
            "Change the letter. Start from 'cover-letter show RUN > letter.txt'. The "
            "company stands after 'An:', the subject after 'Betreff:', and the text "
            "below the first empty line. If one of the three is not in the file, it "
            "stays as it is. Leave out your name and address: the export adds them. "
            "An edit is not an approval: you review the letter again."
        ),
    )
    send_back = commands.add_parser(
        "send-back",
        help="ask for a new draft and say what to change",
        description=(
            "Ask for a new draft and say what to change. The model gets the text of "
            "the letter and your comment. If one of them holds your contact details, "
            "nothing is sent and nothing is saved. The company and the subject stay "
            "as they are: to change them, use 'edit'."
        ),
    )
    retry = commands.add_parser(
        "retry",
        help="go on with a failed or unfinished run",
        description=(
            "Go on at the step that failed or was stopped. The steps before it "
            "don't run again, and the run keeps your comment and your approval. It "
            "also keeps your profile and your me.toml as they were at the failed "
            "command."
        ),
    )
    discard = commands.add_parser(
        "discard",
        help="delete a run for good",
        description=(
            "Delete a run for good, with its letter and its copy of your data. An "
            "exported PDF stays. If another window is still working on the run, "
            "the run comes back: discard it again."
        ),
    )
    serve = commands.add_parser(
        "serve",
        help="start the API for the web app",
        description=(
            "Start the API for the web app. It runs until you press Ctrl+C, and only "
            "this PC can reach it. You can try it in the browser: open /docs on the "
            "address that it prints."
        ),
    )
    serve.add_argument(
        "--demo",
        action="store_true",
        help=(
            "use a fictional person, six fictional jobs and recorded letters: no "
            "model, no network, none of your files. At the end all letters are deleted"
        ),
    )
    serve.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        metavar="PORT",
        help=f"{DEFAULT_PORT} if you don't say otherwise",
    )
    for command in (show, approve, edit, send_back, retry, discard):
        command.add_argument(
            "run_id", metavar="RUN", help="ID of the run, see 'cover-letter list'"
        )
    edit.add_argument("file", metavar="FILE", type=Path, help="your letter, in UTF-8")
    send_back.add_argument(
        "comment", metavar="COMMENT", help="what to change, in quotes"
    )

    namespace = parser.parse_args(argv)
    if namespace.command == "draft":
        if namespace.sample:
            return DraftArgs(ref=None)
        ref = namespace.ref.strip()
        if not ref:
            draft.error("REF must not be empty")
        return DraftArgs(ref)
    if namespace.command == "serve":
        if not 1 <= namespace.port <= MAX_PORT:
            serve.error(f"PORT must be from 1 to {MAX_PORT}")
        return ServeArgs(namespace.port, namespace.demo)
    if namespace.command == "list":
        return ListArgs()
    if namespace.command == "show":
        return ShowArgs(namespace.run_id)
    if namespace.command == "retry":
        return RetryArgs(namespace.run_id)
    if namespace.command == "discard":
        return DiscardArgs(namespace.run_id)
    if namespace.command == "approve":
        return DecideArgs(namespace.run_id, Decision(action="approve"))
    if namespace.command == "edit":
        return DecideArgs(namespace.run_id, _read_edit(namespace.file))
    if not namespace.comment.strip():
        send_back.error("COMMENT must not be empty")
    decision = Decision(action="send_back", text=namespace.comment)
    return DecideArgs(namespace.run_id, decision)


def _read_edit(file: Path) -> Decision:
    try:
        # utf-8-sig drops the BOM that some Windows editors add, and read_text
        # turns their \r\n into \n.
        text = file.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise LetterFileError(f"{file}: {exc.strerror}") from exc
    except UnicodeDecodeError as exc:
        raise LetterFileError(f"{file}: not a UTF-8 text file") from exc
    # show ends the letter with a newline that doesn't belong to it. And after an
    # empty line at the top, the heading would count as text.
    letter = text.strip()
    if not letter:
        raise LetterFileError(f"{file}: the file is empty")
    heading, text = split_heading(letter)
    subject = heading.get(SUBJECT)
    if subject == ():
        raise LetterFileError(f"{file}: there is no subject after '{SUBJECT}'")
    return Decision(
        action="edit", text=text, recipient=heading.get(RECIPIENT), subject=subject
    )
