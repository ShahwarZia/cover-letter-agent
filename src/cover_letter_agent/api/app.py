"""Puts the API together: its routes, its errors, the job board and the saved runs."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from cover_letter_agent.api import (
    career,
    contact,
    facts,
    interview,
    jobs,
    letters,
    profile,
    setup,
)
from cover_letter_agent.api.board import SafeBoard
from cover_letter_agent.api.desk import Desk
from cover_letter_agent.api.errors import add_error_handlers
from cover_letter_agent.api.interview import ModelAtWork
from cover_letter_agent.api.queue import open_queue
from cover_letter_agent.api.sources import Sources
from cover_letter_agent.events import Event

# The names that this PC has for itself. A website that you visit can let its own name
# point to your PC, and your browser would let it read your data (DNS rebinding). But
# its requests still carry its own name, so the API refuses them.
HOSTS = ["127.0.0.1", "localhost"]


def create_app(sources: Sources) -> FastAPI:
    """The API with your files or with the demo. Tests replace parts of ``sources``.

    The job board and the saved runs are open as long as the server runs.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        def report(event: Event) -> None:
            queue.report(event)

        # The queue comes last, so it stops first. As long as it writes a letter, the
        # saved runs must stay open.
        async with (
            sources.open_board() as board,
            sources.open_files() as files,
            sources.open_found_jobs() as found_jobs,
            sources.open_runs(report) as runs,
            open_queue(runs) as queue,
        ):
            app.state.board = SafeBoard(board)
            app.state.files = files
            app.state.found_jobs = found_jobs
            app.state.desk = Desk(runs, queue)
            app.state.model_at_work = ModelAtWork()
            yield

    app = FastAPI(title="cover-letter-agent", lifespan=lifespan)
    app.state.sources = sources
    # No CORS on purpose: the server of the web app will pass the requests on, so no
    # website in a browser ever has to read an answer of this API directly.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS)
    app.include_router(setup.router)
    app.include_router(contact.router)
    app.include_router(facts.router)
    app.include_router(profile.router)
    app.include_router(career.router)
    app.include_router(interview.router)
    app.include_router(jobs.router)
    app.include_router(letters.router)
    add_error_handlers(app)
    return app
