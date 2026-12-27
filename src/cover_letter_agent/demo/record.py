"""Lets a model write the letters of the demo, for ``scripts/record_demo.py``.

It takes the same steps as the app: the same prompt, the same check and the same
correction. So the letters show what the app can do, and not what we can write.
"""

import sys
from asyncio import run, sleep
from pathlib import Path
from textwrap import indent

from cover_letter_agent.demo.board import DemoBoard
from cover_letter_agent.demo.files import LETTERS_FILE, ME_FILE, PROFILE_FILE
from cover_letter_agent.demo.letters import (
    RecordedLetters,
    load_letters,
    save_letters,
)
from cover_letter_agent.demo.runs import open_demo_runs
from cover_letter_agent.events import Event
from cover_letter_agent.inputs.load import Inputs, load_inputs
from cover_letter_agent.llm.settings import SettingsError
from cover_letter_agent.my_runs import my_writer
from cover_letter_agent.output import format_event
from cover_letter_agent.workflow.runs import StepError
from cover_letter_agent.workflow.state import Decision
from cover_letter_agent.writer.types import Draft, LetterRequest, Writer

SEND_BACK = Decision(action="send_back", text="Bitte kürzer.")

# Seconds before each request, because a free key often allows only 5 a minute. Without
# it, the script would stop with HTTP 429 after a few letters. That looks as if the
# requests of the whole day were used up.
PAUSE = 12.0


def main() -> int:
    """Asks the model in your settings. Returns the exit code."""
    try:
        run(record(my_writer(_print_event), LETTERS_FILE))
    except SettingsError as exc:
        print(f"record_demo: error: {exc}", file=sys.stderr)
        return 1
    except StepError as exc:
        saved = "What is saved stays, so you can start it again"
        print(f"record_demo: error: {exc}. {saved}", file=sys.stderr)
        return 1
    return 0


async def record(writer: Writer, file: Path) -> None:
    """Records the letters for each job that has none in ``file``.

    Saves after each job. So if your key allows no more requests today, you can go on
    tomorrow. Raises ``StepError`` if the writer gives no letter.
    """
    board = DemoBoard()
    letters = load_letters(file)
    for ref in board.refs:
        inputs = await load_inputs(ref, board, PROFILE_FILE, ME_FILE)
        print(f"{inputs.job.title}, {inputs.job.employer}")
        if ref in letters:
            _print("recorded already")
            continue
        recorded = await _record_job(inputs, writer)
        if recorded is not None:
            letters[ref] = recorded
            save_letters(letters, file)
            _print("saved")


async def _record_job(inputs: Inputs, writer: Writer) -> RecordedLetters | None:
    """None if the check still finds a problem after the correction.

    Then it prints the letter too. So you see who is wrong, the model or the check.
    """
    recorder = _Recorder(writer)
    async with open_demo_runs(lambda job: recorder, _print_event) as runs:
        letter = await runs.start(inputs)
        first, *corrections = recorder.drafts
        if not letter.problems:
            letter = await runs.decide(letter.run_id, SEND_BACK)
    if letter.problems:
        problems = "\n".join(letter.problems)
        _print(f"not saved, the check still finds:\n{problems}\n\n{letter.text}")
        return None
    return RecordedLetters(
        first=first,
        corrected=corrections[-1] if corrections else None,
        # The last one, because this letter can have a correction too.
        shorter=recorder.drafts[-1],
    )


class _Recorder:
    """Keeps all that a writer writes. A run only keeps its last letter."""

    def __init__(self, writer: Writer) -> None:
        self._writer = writer
        self.drafts: list[Draft] = []

    async def write(self, request: LetterRequest) -> Draft:
        _print(f"waiting {PAUSE:.0f} s ...")
        await sleep(PAUSE)
        draft = await self._writer.write(request)
        self.drafts.append(draft)
        return draft


def _print_event(event: Event) -> None:
    _print(format_event(event))


def _print(text: str) -> None:
    """Below the job that it is about."""
    print(indent(text, "  "))
