"""The writer of the sample: no model, no network."""

from cover_letter_agent.writer.types import Draft, LetterRequest, Paragraph


class FakeWriter:
    """A test letter that shows which inputs arrived."""

    async def write(self, request: LetterRequest) -> Draft:
        job = request.job
        intro = f"dies ist ein Testentwurf für „{job.title}“ ({job.employer})."
        fact_id, fact = next(iter(request.facts.items()))
        paragraphs = [
            Paragraph(facts=(), text=intro),
            Paragraph(facts=(fact_id,), text=fact),
        ]
        if request.comment:
            comment = f"[Kommentar: {request.comment}]"
            paragraphs.append(Paragraph(facts=(), text=comment))
        # The sample ad asks for it, and the sample person has no fact about it.
        return Draft(paragraphs=tuple(paragraphs), gaps=("Kubernetes",))
