"""Start calltrees: the API, and the web UI when frontend/dist exists.

    python src/main.py

That is the whole entry point. Everything configurable comes from environment
variables (all optional -- see docs/service.md):

    CALLTREES_HOST         default 127.0.0.1
    CALLTREES_PORT         default 8000
    CALLTREES_REGISTRY     default config/services.json
    CALLTREES_LOG_LEVEL    default info ("debug" logs every provider request)

The application itself is assembled in calltrees/app.py; from there
the logic flows registry -> jobs -> builds -> api.
"""

import uvicorn

from calltrees.log import default_level, setup_logging
from calltrees.settings import get_settings


def main() -> None:
    setup_logging()
    settings = get_settings()
    print(f"calltrees on http://{settings.host}:{settings.port}  (API docs at /docs)")
    uvicorn.run(
        "calltrees.app:app",
        host=settings.host,
        port=settings.port,
        log_level=default_level(),
    )


if __name__ == "__main__":
    main()
