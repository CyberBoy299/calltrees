"""Start calltrees: the API, and the web UI when frontend/dist exists.

    python src/main.py

That is the whole entry point. Everything configurable comes from environment
variables (all optional -- see docs/service.md):

    CALLTREES_HOST         default 127.0.0.1
    CALLTREES_PORT         default 8000
    CALLTREES_REGISTRY     default config/providers.json
    CALLTREES_LOG_LEVEL    default info ("debug" logs every provider request)
    CALLTREES_LOG_FORMAT   default text ("json" for Filebeat -> Elasticsearch)

The application itself is assembled in calltrees/app.py; from there
the logic flows registry -> jobs -> builds -> api.
"""

import logging

import uvicorn

from calltrees.log import setup_logging
from calltrees.settings import get_settings


def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level, settings.log_format)
    logging.getLogger("calltrees").info(
        "starting", extra={"host": settings.host, "port": settings.port}
    )
    uvicorn.run(
        "calltrees.app:app",
        host=settings.host,
        port=settings.port,
        # We own logging; let uvicorn's loggers propagate to our root handler
        # (one consistent format) and use our own request-logging middleware.
        log_config=None,
        access_log=False,
    )


if __name__ == "__main__":
    main()
