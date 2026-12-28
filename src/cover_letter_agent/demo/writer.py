"""The writer of the demo. It asks no model and gives back what one wrote before."""

from asyncio import sleep

from cover_letter_agent.demo.letters import RecordedLetters
from cover_letter_agent.writer.types import (
    Draft,
    LetterRequest,
    WriterError,
    with_typed,
)

# Seconds before each letter. The web app asks every two seconds how a letter is doing,
# so you can see each step on the page.
PAUSE = 5.0


class RecordedWriter:
    def __init__(self, letters: RecordedLetters) -> None:
        self._letters = letters

    async def write(self, request: LetterRequest) -> Draft:
        """Whatever the comment says, the answer is the shorter letter."""
        await sleep(PAUSE)
        return with_typed(self._recorded(request), request.typed)

    def _recorded(self, request: LetterRequest) -> Draft:
        if request.comment:
            return self._letters.shorter
        if not request.problems:
            return self._letters.first
        if self._letters.corrected is None:
            # You can get here with a very long heading that needs a second page.
            raise WriterError("the demo has no correction for this letter")
        return self._letters.corrected
