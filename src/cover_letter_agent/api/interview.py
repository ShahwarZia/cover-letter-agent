"""``/interview``: questions about your career, topic by topic.

No chat: each message would cost a request, and a free key allows only a few a day.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, StringConstraints

from cover_letter_agent.api.errors import (
    BusyError,
    NoAnswerError,
    NoCareerError,
    Problem,
)
from cover_letter_agent.api.jobs import MyFiles, MyProfile, MySources
from cover_letter_agent.inputs.me import NoContactError, load_contact, load_facts
from cover_letter_agent.interview.answers import with_answers, with_sentences
from cover_letter_agent.interview.career import load_career
from cover_letter_agent.interview.prepare import Known, prepare
from cover_letter_agent.interview.sentences import Context, write_sentences
from cover_letter_agent.interview.topics import (
    Interview,
    Topic,
    load_interview,
    save_interview,
)
from cover_letter_agent.paths import Files
from cover_letter_agent.workflow.runs import refuse_contact_details

MAX_ANSWER = 2000  # characters


class ModelAtWork:
    """What the model is writing right now. So a second click costs no request."""

    def __init__(self) -> None:
        self._running: set[str] = set()

    @contextmanager
    def on(self, work: str) -> Iterator[None]:
        """Raises ``BusyError`` if it is already writing this."""
        if work in self._running:
            raise BusyError
        self._running.add(work)
        try:
            yield
        finally:
            self._running.remove(work)


class NoValues(BaseModel):
    """``{}``. A website that you visit can't send JSON to this API without asking your
    browser first. So it can't start a request to the model."""


class Answers(BaseModel):
    """One for each question of the topic, in their order. Empty if you skip it."""

    answers: list[
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_ANSWER)]
    ]


def _model_at_work(request: Request) -> ModelAtWork:
    model_at_work: ModelAtWork = request.app.state.model_at_work
    return model_at_work


MyModelAtWork = Annotated[ModelAtWork, Depends(_model_at_work)]

router = APIRouter(prefix="/interview")


@router.get("")
async def get_interview(files: MyFiles) -> Interview:
    """It has no topics as long as you haven't prepared it."""
    return load_interview(files.interview)


@router.post(
    "",
    responses={
        409: {"model": Problem},
        500: {"model": Problem},
        502: {"model": Problem},
    },
)
async def prepare_interview(
    _: NoValues,
    sources: MySources,
    files: MyFiles,
    profile: MyProfile,
    model_at_work: MyModelAtWork,
) -> Interview:
    """Makes the topics, or after a new CV only the new ones. Your answers stay.

    One request to the model, or none if no station of your career is new.
    """
    career = load_career(files.career)
    if career is None:
        raise NoCareerError
    known = Known(career, profile.skills, load_facts(files.me))
    with model_at_work.on("questions"):
        return await prepare(sources.pick_reader, known, files.interview, date.today())


@router.put(
    "/topics/{topic_id}/answers",
    responses={
        404: {"model": Problem},
        409: {"model": Problem},
        500: {"model": Problem},
    },
)
async def put_answers(topic_id: str, new: Answers, files: MyFiles) -> Topic:
    """Saves what you have typed. It asks no model, so nothing is lost if that fails.

    The sentences of an answer that you have changed are gone after that.
    """
    interview = load_interview(files.interview)
    topic = with_answers(interview.topic(topic_id), new.answers)
    _refuse_contact_details(topic, files)
    save_interview(interview.replace(topic), files.interview)
    return topic


@router.post(
    "/topics/{topic_id}/sentences",
    responses={
        404: {"model": Problem},
        409: {"model": Problem},
        500: {"model": Problem},
        502: {"model": Problem},
    },
)
async def write_topic(
    topic_id: str,
    sources: MySources,
    files: MyFiles,
    profile: MyProfile,
    model_at_work: MyModelAtWork,
) -> Topic:
    """Lets the model turn your answers into sentences: one request.

    They take the place of the old ones. The model can also ask back, once for each
    topic. Then the topic has one or two questions more.
    """
    interview = load_interview(files.interview)
    before = interview.topic(topic_id)
    if not before.is_answered:
        raise NoAnswerError
    # Again, because your contact details can be other ones since you typed this.
    _refuse_contact_details(before, files)
    context = Context(interview, profile, load_facts(files.me))
    with model_at_work.on(topic_id):
        reader = sources.pick_reader()
        written = await write_sentences(reader, before, context, date.today())
    # Read again: you can have typed something while the model was writing.
    interview = load_interview(files.interview)
    topic = with_sentences(interview.topic(topic_id), before, written)
    save_interview(interview.replace(topic), files.interview)
    return topic


def _refuse_contact_details(topic: Topic, files: Files) -> None:
    try:
        contact = load_contact(files.me)
    except NoContactError:
        return  # then nobody knows them
    for question in topic.questions:
        refuse_contact_details("your answer", question.answer, [contact])
