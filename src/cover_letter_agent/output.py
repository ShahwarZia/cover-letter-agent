"""What the commands print besides the letter. ``cli.py`` picks the stream."""

from collections.abc import Sequence

from cover_letter_agent.workflow.runs import Letter


def format_status(letter: Letter) -> str:
    """Where the run stands. For a review also the problems and the next commands."""
    if letter.status == "exported":
        status = f"exported to {letter.path}"
    elif letter.status == "unfinished":
        status = "unfinished, a step failed or is still running"
    else:
        status = "waiting for your decision"
    lines = [f"run {letter.run_id}, version {letter.version}: {status}"]
    if letter.job is not None:
        lines.append(f"job: {letter.job.title}, {letter.job.employer}")
    if letter.status == "waiting":
        problems = [f"problem: {problem}" for problem in letter.problems]
        lines += problems or ["problems: none"]
        lines += [
            "next:",
            f"  cover-letter approve {letter.run_id}",
            f"  cover-letter edit {letter.run_id} FILE",
            f'  cover-letter send-back {letter.run_id} "COMMENT"',
        ]
    return "\n".join(lines)


def format_list(letters: Sequence[Letter]) -> str:
    """One line per run."""
    return "\n".join(_list_line(letter) for letter in letters)


def _list_line(letter: Letter) -> str:
    columns = [
        letter.run_id,
        f"version {letter.version}",
        f"problems: {len(letter.problems)}",
    ]
    if letter.job is not None:  # last, because its length varies
        columns.append(f"{letter.job.title}, {letter.job.employer}")
    return "  ".join(columns)
