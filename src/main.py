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

import ipaddress
import logging
import os
import socket

import uvicorn

from calltrees.log import setup_logging
from calltrees.settings import Settings, get_settings

# Set in every pod by Kubernetes and OpenShift alike, and by nothing else --
# which is all this file needs to know about where it is running.
IN_CLUSTER = "KUBERNETES_SERVICE_HOST"


def check_listen_address(settings: Settings) -> None:
    """Resolve the address we are about to listen on, and explain a failure.

    uvicorn resolves `host` itself, and a name it cannot resolve surfaces as a
    bare `socket.gaierror` -- "[Errno 8] nodename nor servname provided, or not
    known" on BSD/macOS, "[Errno -2] Name or service not known" on glibc --
    with nothing in it naming the setting that was wrong. In a container that
    is the most confusing way there is to fail: the deployment looks healthy up
    to the moment it crash-loops, and the log holds one line about a nodename
    nobody typed.

    Two mistakes account for nearly all of it, and they are opposites:

      * a listening address is an interface of THIS container, never the name
        of the service, route or pod in front of it -- those resolve outside
        the pod, or nowhere, and binding is not a lookup you can fix with DNS;
      * 127.0.0.1 resolves perfectly and is still wrong in a pod, because the
        only thing that can reach a loopback socket is the pod itself, so the
        service in front of it gets connections refused forever.

    The first is fatal here rather than in uvicorn, with the variable named.
    The second cannot be fatal -- a loopback bind is right on a laptop -- so it
    is a warning that says what will happen.
    """
    logger = logging.getLogger("calltrees")
    # "" is uvicorn's own spelling of every interface, and legitimate.
    host = settings.host or "0.0.0.0"
    try:
        socket.getaddrinfo(host, settings.port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SystemExit(
            f"cannot listen on CALLTREES_HOST={settings.host!r}: that name does "
            f"not resolve here ({exc}). This setting is an interface of this "
            f"container, not the name of the service or route in front of it -- "
            f"use 0.0.0.0 to accept traffic on every interface (what a pod "
            f"needs), or 127.0.0.1 for this machine only."
        ) from None

    if os.environ.get(IN_CLUSTER) and _loopback(host):
        logger.warning(
            "listening on %s inside a cluster: only this pod can reach that "
            "address, so the service in front of it will see connections "
            "refused. Set CALLTREES_HOST=0.0.0.0.",
            host,
            extra={"event": "startup.loopback_bind", "host": host},
        )


def _loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level, settings.log_format)
    logging.getLogger("calltrees").info(
        "starting", extra={"host": settings.host, "port": settings.port}
    )
    check_listen_address(settings)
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
