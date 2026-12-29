"""What happens to a topic: your answers, the new sentences, and its end."""

from collections.abc import Sequence

from cover_letter_agent.interview.sentences import Written
from cover_letter_agent.interview.topics import Question, Sentence, Topic


class OtherQuestionsError(Exception):
    """The page shows an older form of this topic."""

    def __init__(self) -> None:
        super().__init__("this topic has other questions now, load it again")


class TopicDoneError(Exception):
    """You have approved it already, for example with the first of two clicks."""

    def __init__(self) -> None:
        super().__init__("this topic is done, bring it back to add something")


def with_answers(topic: Topic, answers: Sequence[str]) -> Topic:
    """One answer for each question, in their order. An empty one takes it back.

    A sentence goes if one of its answers is another one now. Raises
    ``OtherQuestionsError``, or ``TopicDoneError``: an old tab must not bring back the
    answers that the approval has deleted.
    """
    if topic.is_done:
        raise TopicDoneError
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
    follow_ups = tuple(
        Question(text=text, follow_up=True) for text in written.follow_ups
    )
    return now.model_copy(
        update={
            "sentences": _still_true(
                written.sentences, before.questions, now.questions
            ),
            "questions": (*now.questions, *follow_ups),
            "asked_back": now.asked_back or bool(follow_ups),
        }
    )


def when_done(topic: Topic) -> Topic:
    """Only your facts stay, and they are in ``me.toml``.

    Your answers, the sentences and the questions that the model has asked back are
    deleted.
    """
    return topic.model_copy(
        update={
            "state": "done",
            "questions": tuple(
                Question(text=question.text)
                for question in topic.questions
                if not question.follow_up
            ),
            "sentences": (),
            "asked_back": False,
        }
    )


def when_skipped(topic: Topic, *, skipped: bool) -> Topic:
    """Your answers stay, so nothing is lost if you bring it back.

    You can also bring back a topic that is done. Raises ``TopicDoneError`` if you skip
    one.
    """
    if skipped and topic.is_done:
        raise TopicDoneError
    return topic.model_copy(update={"state": "skipped" if skipped else "open"})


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
