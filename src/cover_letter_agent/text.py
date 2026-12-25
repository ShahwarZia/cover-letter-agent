"""Text from outside: the job board and the model."""

from job_match_agent.output import clean


def clean_lines(text: str) -> str:
    """``clean`` for a text with several lines.

    Line breaks stay, as ``\\n``. ``clean`` alone would turn them into spaces.
    """
    return "\n".join(clean(line) for line in text.splitlines())
