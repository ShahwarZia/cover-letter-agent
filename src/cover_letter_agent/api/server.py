"""Runs the API on this PC, with the web server uvicorn."""

from copy import deepcopy

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from cover_letter_agent.api.app import create_app

# Only programs on this PC can reach this address. With "0.0.0.0", everybody in your
# network could read your data.
HOST = "127.0.0.1"

# Seconds that a running request still has after Ctrl+C. Without a limit, uvicorn waits
# for the whole search, up to a minute if the job board is slow.
STOP_TIMEOUT = 5


def serve(port: int) -> None:
    """Runs until Ctrl+C, then returns normally.

    If the server can't start, uvicorn says why and raises ``SystemExit``.
    """
    logs = deepcopy(LOGGING_CONFIG)
    # uvicorn writes a line for each request to stdout. Here that is only for results.
    logs["handlers"]["access"]["stream"] = "ext://sys.stderr"
    # The warnings of the API get the same form as uvicorn's lines.
    logs["loggers"]["cover_letter_agent"] = {"handlers": ["default"]}
    uvicorn.run(
        create_app(),
        host=HOST,
        port=port,
        log_config=logs,
        timeout_graceful_shutdown=STOP_TIMEOUT,
    )
