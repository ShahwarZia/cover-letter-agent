"""The check of the length. The review shows the problem; you can still approve."""

from cover_letter_agent.export.pdf import ExportError, WholeLetter, count_pages


def find_problems(letter: WholeLetter) -> list[str]:
    """Counts pages and not words, because the same number of words can need one or two.

    That depends on the paragraphs and on the lines of the company and the subject.
    """
    try:
        pages = count_pages(letter)
    except ExportError:
        return []  # the export will say it
    return [f"the letter needs {pages} pages"] if pages > 1 else []
