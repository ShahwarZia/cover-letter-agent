"""Puts the API together: its routes, its errors, the job board and your profile."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from job_match_agent.profile import Profile

from cover_letter_agent.api import jobs
from cover_letter_agent.api.board import OpenBoard, SafeBoard, open_ba
from cover_letter_agent.api.errors import add_error_handlers
from cover_letter_agent.inputs.load import load_saved_profile
from cover_letter_agent.paths import profile_file

# The names that this PC has for itself. A website that you visit can let its own name
# point to your PC, and your browser would let it read your data (DNS rebinding). But
# its requests still carry its own name, so the API refuses them.
HOSTS = ["127.0.0.1", "localhost"]


def _my_profile() -> Profile:
    return load_saved_profile(profile_file())


def create_app(
    open_board: OpenBoard = open_ba,
    load_profile: Callable[[], Profile] = _my_profile,
) -> FastAPI:
    """The API. Tests give their own job board and profile.

    The job board is open as long as the server runs. The profile is loaded at each
    request, so a change in the file counts at once.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_board() as board:
            app.state.board = SafeBoard(board)
            yield

    app = FastAPI(title="cover-letter-agent", lifespan=lifespan)
    app.state.load_profile = load_profile
    # No CORS on purpose: the server of the web app will pass the requests on, so no
    # website in a browser ever has to read an answer of this API directly.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS)
    app.include_router(jobs.router)
    add_error_handlers(app)
    return app
