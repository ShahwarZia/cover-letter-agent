"""Checks of the text. The review shows the problems; they don't block an approval."""

MAX_WORDS = 300  # a normal letter with more needs a second page


def find_problems(text: str) -> list[str]:
    problems = []
    words = len(text.split())
    if words > MAX_WORDS:
        problems.append(f"{words} words, more than the limit of {MAX_WORDS}")
    return problems
