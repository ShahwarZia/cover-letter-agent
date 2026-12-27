"""Runs the API on this PC, with the web server uvicorn."""

import logging
import re
from copy import deepcopy

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.sources import Sources

# Only programs on this PC can reach this address. With "0.0.0.0", everybody in your
# network could read your data.
HOST = "127.0.0.1"

# Seconds that a running request still has after Ctrl+C. Without a limit, uvicorn waits
# for the whole search, up to a minute if the job board is slow.
STOP_TIMEOUT = 5

# uvicorn's line for a request that only asks how the letters are doing, if it works:
# 127.0.0.1:50000 - "GET /letters/0123456789ab HTTP/1.1" 200
_ASKS_FOR_LETTERS = re.compile(r'"GET /letters(/\w+)? HTTP/\S+" 200$')


def needs_a_line(record: logging.LogRecord) -> bool:
    """For all requests but the ones above.

    The web app sends one every two seconds while a letter is written. With a line for
    each, nobody would find a warning in the terminal any more.
    """
    return _ASKS_FOR_LETTERS.search(record.getMessage()) is None


def serve(port: int, sources: Sources) -> None:
    """Runs until Ctrl+C, then returns normally.

    If the server can't start, uvicorn says why and raises ``SystemExit``.
    """
    logs = deepcopy(LOGGING_CONFIG)
    # uvicorn writes a line for each request to stdout. Here that is only for results.
    logs["handlers"]["access"]["stream"] = "ext://sys.stderr"
    logs["handlers"]["access"]["filters"] = [needs_a_line]
    # The warnings of the API get the same form as uvicorn's lines.
    logs["loggers"]["cover_letter_agent"] = {"handlers": ["default"]}
    uvicorn.run(
        create_app(sources),
        host=HOST,
        port=port,
        log_config=logs,
        timeout_graceful_shutdown=STOP_TIMEOUT,
    )
