"""One JSON POST, told properly when it goes wrong.

Three service packages talk to an outside HTTP endpoint that takes JSON and
answers with JSON -- `scoring/`, `identity/`, `transcripts/` -- and all three
need the same care around it, which is mostly about the failure:

  * the response BODY of a rejected request is where the service says *why*,
    so it belongs in the message a user sees, not only in a log nobody is
    reading yet;
  * a request body is logged alongside it, because "400 Bad Request" without
    the thing that was sent is a guessing game;
  * both come back as one `RuntimeError` with a sentence in it, because every
    caller here catches broadly and reports rather than raising -- these are
    optional commentaries on a forest, and none of them may fail a build.

Written against `urllib` rather than `requests` for the same reason the CDR
sources are: nothing in this package requires a third-party HTTP client, so a
deployment installs nothing extra to turn any of these features on.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any

from calltrees.engine.errors import unreachable

__all__ = ["post_json"]


def post_json(
    url: str,
    payload: dict[str, Any],
    *,
    headers: dict[str, str] | None = None,
    auth_token: str = "",
    timeout: float = 30.0,
    logger: logging.Logger,
    event: str,
) -> Any:
    """POST `payload` as JSON and return the decoded answer.

    `event` names this caller in the structured log ("scoring", "identity"),
    so one log stream still says which service was being talked to.
    """
    sent = json.dumps(payload)
    sending = {"Content-Type": "application/json", **(headers or {})}
    if auth_token:
        sending.setdefault("Authorization", f"Bearer {auth_token}")

    request = urllib.request.Request(
        url, data=sent.encode("utf-8"), headers=sending, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        answer = error_body(exc)
        logger.error(
            "%s service %s %s from %s: %s",
            event, exc.code, exc.reason, url, answer or "(no response body)",
            extra={"event": f"{event}.http_error", "http_status": exc.code,
                   "request_body": sent, "response_body": answer},
        )
        message = f"{exc.code} from {url}: {exc.reason}"
        raise RuntimeError(
            f"{message} -- service says: {answer}" if answer else message
        ) from None
    except urllib.error.URLError as exc:
        logger.error(
            "cannot reach the %s service at %s: %s", event, url, exc.reason,
            extra={"event": f"{event}.unreachable", "error": str(exc.reason)},
        )
        raise RuntimeError(unreachable(url, exc.reason)) from None


def error_body(exc: urllib.error.HTTPError, limit: int = 500) -> str:
    """The response body of a failed request, truncated to stay one log line."""
    try:
        text = exc.read().decode("utf-8", "replace").strip()
    except Exception:  # noqa: BLE001 - diagnostics must never mask the real error
        return ""
    return text[:limit] + ("..." if len(text) > limit else "")
