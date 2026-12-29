"""Puts your answers and the new sentences into a topic."""

from collections.abc import Sequence

from cover_letter_agent.interview.sentences import Written
from cover_letter_agent.interview.topics import Question, Sentence, Topic


class OtherQuestionsError(Exception):
    """The page shows an older form of this topic."""

    def __init__(self) -> None:
        super().__init__("this topic has other questions now, load it again")


def with_answers(topic: Topic, answers: Sequence[str]) -> Topic:
    """One answer for each question, in their order. An empty one takes it back.

    A sentence goes if one of its answers is another one now. Raises
    ``OtherQuestionsError``.
    """
    if len(answers) != len(topic.questions):
        raise OtherQuestionsError
    questions = tuple(
        question.model_copy(update={"answer": answer})
        for question, answer in zip(topic.questions, answers, strict=True)
    )
    sentences = _still_true(topic.sentences, topic.questions, questions)
    return topic.model_copy(update={"questions": questions, "sentences": sentences})


def with_sentences(now: Topic, before: Topic, written: Written) -> Topic:
    """In place of the old ones. ``before`` is the topic as the model has read it.

    You can have changed an answer while it was writing.
    """
    follow_ups = tuple(Question(text=text) for text in written.follow_ups)
    return now.model_copy(
        update={
            "sentences": _still_true(
                written.sentences, before.questions, now.questions
            ),
            "questions": (*now.questions, *follow_ups),
            "asked_back": now.asked_back or bool(follow_ups),
        }
    )


def _still_true(
    sentences: Sequence[Sentence], before: Sequence[Question], now: Sequence[Question]
) -> tuple[Sentence, ...]:
    """Those whose questions and answers haven't changed."""
    same = {
        number
        for number, (old, new) in enumerate(zip(before, now, strict=False), start=1)
        if old == new
    }
    return tuple(
        sentence for sentence in sentences if same.issuperset(sentence.questions)
    )
