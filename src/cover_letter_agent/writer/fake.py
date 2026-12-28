"""The writer of the sample: no model, no network."""

from cover_letter_agent.writer.types import (
    Draft,
    LetterRequest,
    Paragraph,
    with_typed,
)


class FakeWriter:
    """A test letter that shows which inputs arrived."""

    async def write(self, request: LetterRequest) -> Draft:
        job = request.job
        intro = f"dies ist ein Testentwurf für „{job.title}“ ({job.employer})."
        fact_id, fact = next(iter(request.facts.items()))
        texts = [intro, fact]
        if request.comment:
            texts.append(f"[Kommentar: {request.comment}]")
        if request.problems:
            texts.append("[Korrigiert]")
        draft = Draft(
            # Each one names the fact, because without one the check finds a problem.
            paragraphs=tuple(Paragraph(facts=(fact_id,), text=text) for text in texts),
            # The sample ad asks for it, and the sample person has no fact about it.
            gaps=("Kubernetes",),
        )
        return with_typed(draft, request.typed)
