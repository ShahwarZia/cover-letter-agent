"""What the commands print besides the letter. ``cli.py`` picks the stream."""

from collections.abc import Sequence

from cover_letter_agent.workflow.runs import Letter


def format_status(letter: Letter) -> str:
    """Where the run stands. For a review also the problems and the next commands."""
    run = f"run {letter.run_id}, version {letter.version}"
    if letter.status == "exported":
        return f"{run}: exported to {letter.path}"
    if letter.status == "unfinished":
        return f"{run}: unfinished, a step failed or is still running"
    problems = [f"problem: {problem}" for problem in letter.problems]
    return "\n".join(
        [
            f"{run}: waiting for your decision",
            *(problems or ["problems: none"]),
            "next:",
            f"  cover-letter approve {letter.run_id}",
            f"  cover-letter edit {letter.run_id} FILE",
            f'  cover-letter send-back {letter.run_id} "COMMENT"',
        ]
    )


def format_list(letters: Sequence[Letter]) -> str:
    """One line per run."""
    return "\n".join(
        f"{letter.run_id}  version {letter.version}  problems: {len(letter.problems)}"
        for letter in letters
    )
