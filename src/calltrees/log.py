"""Logging setup for the service.

One line per event, with the logger name saying which layer spoke:

    12:04:11 ERROR   calltrees.remote: 400 Bad Request from https://...

Level comes from CALLTREES_LOG_LEVEL. At `debug`, every
outgoing provider request is logged with its exact body -- the first thing to
reach for when an internal service rejects a query and you need to see what
was actually sent.
"""

from __future__ import annotations

import logging
import os

__all__ = ["setup_logging", "default_level"]

FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
DATE_FORMAT = "%H:%M:%S"


def default_level() -> str:
    return os.environ.get("CALLTREES_LOG_LEVEL", "info")


def setup_logging(level: str | None = None) -> None:
    name = (level or default_level()).upper()
    logging.basicConfig(
        level=getattr(logging, name, logging.INFO),
        format=FORMAT,
        datefmt=DATE_FORMAT,
    )
