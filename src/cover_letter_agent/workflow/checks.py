"""Checks of the text. The review shows the problems; they don't block an approval."""

MAX_WORDS = 400


def find_problems(text: str) -> list[str]:
    problems = []
    words = len(text.split())
    if words > MAX_WORDS:
        problems.append(f"{words} words, more than the limit of {MAX_WORDS}")
    return problems
