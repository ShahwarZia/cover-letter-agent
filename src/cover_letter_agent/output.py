"""What the commands print. ``cli.py`` picks the stream."""

from collections.abc import Sequence

from cover_letter_agent.events import (
    AsksModel,
    AsksOnceMore,
    Corrects,
    Event,
    NoAnswer,
    NoSchema,
)
from cover_letter_agent.heading import heading_text
from cover_letter_agent.workflow.runs import Letter


def format_event(event: Event) -> str:
    """What you see while you wait for a letter."""
    if isinstance(event, AsksModel):
        return f"asking {event.model} ..."
    if isinstance(event, NoAnswer):
        after = f", next: {event.next_model}" if event.next_model else ""
        return f"{event.model}: {event.reason}{after}"
    if isinstance(event, AsksOnceMore):
        return f"once more in {event.pause:.0f} s: {', '.join(event.models)}"
    if isinstance(event, NoSchema):
        return f"{event.model}: takes no JSON schema, once more without it"
    if isinstance(event, Corrects):
        problems = "".join(f"\n  {problem}" for problem in event.problems)
        return (
            f"the check found problems in version {event.version}, "
            f"now correcting them:{problems}"
        )
    # Only NotCorrected is left.
    return f"version {event.version} stays as it is: {event.reason}"


def format_letter(letter: Letter) -> str:
    """The heading, an empty line and the text, as ``edit`` reads them again."""
    if not letter.text:
        return ""  # there is no letter yet
    return f"{heading_text(letter.recipient, letter.subject)}\n\n{letter.text}"


def format_status(letter: Letter) -> str:
    """Where the run stands and the next commands.

    For a review also what helps you to decide: an address to check, the facts, the
    gaps and the problems.
    """
    if letter.status == "exported":
        status = f"exported to {letter.path}"
    elif letter.status == "failed":
        status = "failed"
    elif letter.status == "unfinished":
        status = "unfinished, stopped or still running in another window"
    else:
        status = "waiting for your decision"
    lines = [f"run {letter.run_id}, version {letter.version}: {status}"]
    if letter.job is not None:
        lines.append(f"job: {letter.job.title}, {letter.job.employer}")
    if letter.changed:
        lines.append(format_changed(letter))
    if letter.status == "failed":
        lines.append(_what_failed(letter))
    if letter.status == "waiting":
        if letter.has_address_from_ad:
            lines.append(
                "address: the place of work from the ad, "
                "so check if the company is there"
            )
        if letter.paragraphs:
            lines += _facts_and_gaps(letter)
        lines += [f"left out by the writer: {text}" for text in letter.left_out]
        problems = [f"problem: {problem}" for problem in letter.problems]
        lines += problems or ["problems: none"]
    if letter.status != "exported":
        lines += ["next:", *_next_commands(letter)]
    return "\n".join(lines)


def _facts_and_gaps(letter: Letter) -> list[str]:
    # Not the paragraphs without a fact, like the greeting. The numbers stay, because
    # the problems name them.
    facts = " | ".join(
        f"paragraph {number}: {', '.join(paragraph.facts)}"
        for number, paragraph in enumerate(letter.paragraphs, start=1)
        if paragraph.facts
    )
    gaps = ", ".join(letter.gaps) or "nothing"
    return [f"facts: {facts or 'none'}", f"not in your facts: {gaps}"]


def _what_failed(letter: Letter) -> str:
    if not letter.text:
        return "the letter wasn't written"
    saved = f"version {letter.version} is"
    # No "review": if that step raises an error, the run still waits.
    return {
        "draft": f"the new letter wasn't written, {saved} still saved",
        "check": f"the letter wasn't checked, {saved} saved",
        "fix": f"the letter wasn't corrected, {saved} still saved",
        "export": f"the letter wasn't exported, {saved} still saved",
    }[letter.failed_step]


def _next_commands(letter: Letter) -> list[str]:
    """All that the run takes now. For a waiting run only the decisions."""
    run_id = letter.run_id
    commands = []
    if letter.status != "waiting":
        commands.append(f"  cover-letter retry {run_id}")
    if letter.takes_decision:
        commands += [
            f"  cover-letter approve {run_id}",
            f"  cover-letter edit {run_id} FILE",
            f'  cover-letter send-back {run_id} "COMMENT"',
        ]
    if letter.status != "waiting":
        commands.append(f"  cover-letter discard {run_id}")
    return commands


def format_changed(letter: Letter) -> str:
    """The files that the last decision found changed."""
    names = {"profile": "profile", "me": "me.toml"}
    files = ", ".join(names[name] for name in letter.changed)
    return f"changed and loaded again: {files}"


def format_list(letters: Sequence[Letter]) -> str:
    """One line per run."""
    return "\n".join(_list_line(letter) for letter in letters)


def _list_line(letter: Letter) -> str:
    columns = [
        letter.run_id,
        f"{letter.status:<10}",  # as wide as "unfinished"
        f"version {letter.version}",
        f"problems: {len(letter.problems)}",
    ]
    if letter.job is not None:  # last, because its length varies
        columns.append(f"{letter.job.title}, {letter.job.employer}")
    return "  ".join(columns)
