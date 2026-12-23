"""Who writes the letter. So far only a fake: no model and no ad."""

from typing import Protocol

# A fictional person and company.
LETTER = """\
Sehr geehrte Damen und Herren,

Ihre Anzeige für eine Stelle in der Softwareentwicklung hat mich sofort
angesprochen. Seit drei Jahren entwickle ich bei der Beispiel GmbH in
Musterstadt interne Werkzeuge mit Python und betreue sie im Betrieb.

Über eine Einladung zu einem Gespräch freue ich mich sehr.

Mit freundlichen Grüßen
Mara Beispiel"""


class Writer(Protocol):
    async def write(self, comment: str) -> str:
        """Returns the text of a letter.

        ``comment`` says what to change. It is empty for the first draft.
        """
        ...


class FakeWriter:
    """Always the same letter, plus the comment to show that it arrived."""

    async def write(self, comment: str) -> str:
        if not comment:
            return LETTER
        return f"{LETTER}\n\n[Testentwurf. Kommentar: {comment}]"
