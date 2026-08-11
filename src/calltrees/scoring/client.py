"""CallScorer: call ids in, one score each out.

Written against `urllib` rather than `requests` for the same reason the CDR
sources are: this package brings no third-party dependency for talking HTTP,
so a deployment installs nothing extra to turn scoring on. That makes the
scorer's switches one fewer than the summariser's -- there is no optional SDK
to be missing, only the config file and the per-build flag.

Three design points, and they are the ones that make batching safe:

**Batches ignore tree boundaries, and that is fine.** A request carries the
next `batch_size` call ids in reading order, whichever trees they came from,
because the service scores calls and has no notion of a tree. Nothing about
the response is positional -- every score arrives labelled with its own call
id and is reattached by `engine.scores.apply_scores`, which fans it out to
every tree that call sits in. The one thing that would break this is trusting
the ORDER of the response, so nothing here does: a service that returns the
scores shuffled, deduplicated, or short is handled identically.

**Ids we never asked about are dropped.** A shared endpoint answering a wider
question than ours would otherwise attach a score to a call that is not in
this forest and quietly move a tree's number. `_usable` keeps the intersection
and the report counts the difference.

**A failed scoring run is never a failed build.** The forest is the product and
the scores are a judgement on it, so an unreachable endpoint, a 500, a batch
that times out, or a body in a shape nobody expected costs the caller the
colours, not the trees.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any

from .config import ScoringConfig

__all__ = ["CallScorer", "ScoreFetch"]

logger = logging.getLogger("calltrees.scoring")

# What a template body may interpolate. Deliberately the {{...}} spelling the
# CDR sources already use, so one convention covers both files.
_PLACEHOLDER = "{{call_ids}}"


class ScoreFetch:
    """What came back, and what did not.

    `scores` maps call id -> score. `error` is a human-readable reason when the
    whole attempt failed or some batches did, and `truncated` counts calls that
    were never sent because the build had more than `max_calls` of them. Both
    are reported rather than hidden: a partial scoring that looks complete is
    worse than one that says what it is missing.
    """

    def __init__(self, scores: dict[str, float] | None = None,
                 error: str = "", truncated: int = 0):
        self.scores = scores or {}
        self.error = error
        self.truncated = truncated


class CallScorer:
    """Fetches a score per call id from the configured service, in batches."""

    def __init__(self, config: ScoringConfig):
        self._config = config

    @property
    def config(self) -> ScoringConfig:
        """Read-only: the caller needs the aggregation and the scale to fold."""
        return self._config

    def available(self) -> bool:
        """True when this deployment can actually score.

        The API advertises this so the UI can hide the control rather than
        offering a switch that would do nothing.
        """
        return bool(self._config.enabled and self._config.url)

    def score(self, call_ids: list[str]) -> ScoreFetch:
        if not call_ids:
            return ScoreFetch()
        if not self.available():
            return ScoreFetch(error="scoring is not configured on this server")

        config = self._config
        truncated = max(len(call_ids) - config.max_calls, 0)
        if truncated:
            logger.info(
                "scoring the first %d of %d call(s)", config.max_calls, len(call_ids),
                extra={"event": "scoring.truncated", "calls": len(call_ids),
                       "max_calls": config.max_calls},
            )
        wanted = call_ids[: config.max_calls]
        asked = set(wanted)

        scores: dict[str, float] = {}
        failures: list[str] = []
        for start in range(0, len(wanted), config.batch_size):
            batch = wanted[start : start + config.batch_size]
            try:
                scores.update(self._one_batch(batch, asked))
            except Exception as exc:  # noqa: BLE001 -- see the module docstring
                logger.warning(
                    "score batch failed: %s", exc,
                    extra={"event": "scoring.batch_error", "calls": len(batch)},
                )
                failures.append(str(exc))

        error = ""
        if failures and not scores:
            error = failures[0]
        elif failures:
            error = f"{len(failures)} batch(es) failed: {failures[0]}"
        return ScoreFetch(scores=scores, error=error, truncated=truncated)

    # -- internals ---------------------------------------------------------

    def _one_batch(self, batch: list[str], asked: set[str]) -> dict[str, float]:
        body = self._post(self._body(batch))
        return self._usable(self._parse(body), asked)

    def _body(self, batch: list[str]) -> dict[str, Any]:
        shape = self._config.request
        if shape.body_template is not None:
            return _fill(shape.body_template, batch)
        return {shape.ids_key: list(batch)}

    def _post(self, payload: dict[str, Any]) -> Any:
        config = self._config
        sent = json.dumps(payload)
        headers = {"Content-Type": "application/json", **config.headers}
        if config.auth_token:
            headers.setdefault("Authorization", f"Bearer {config.auth_token}")

        request = urllib.request.Request(
            config.url, data=sent.encode("utf-8"), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(
                request, timeout=config.timeout_seconds
            ) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            # The body is where the service says WHY it refused; it belongs in
            # the message, not only in a log nobody is reading yet.
            answer = _error_body(exc)
            logger.error(
                "scoring service %s %s from %s: %s",
                exc.code, exc.reason, config.url, answer or "(no response body)",
                extra={"event": "scoring.http_error", "http_status": exc.code,
                       "request_body": sent, "response_body": answer},
            )
            message = f"{exc.code} from {config.url}: {exc.reason}"
            raise RuntimeError(
                f"{message} -- service says: {answer}" if answer else message
            ) from None
        except urllib.error.URLError as exc:
            logger.error(
                "cannot reach the scoring service at %s: %s", config.url, exc.reason,
                extra={"event": "scoring.unreachable", "error": str(exc.reason)},
            )
            raise RuntimeError(
                f"cannot reach {config.url}: {exc.reason}"
            ) from None

    def _parse(self, body: Any) -> dict[str, float]:
        """The response, in whatever shape this service answers in.

        Two shapes, because internal services split roughly evenly between
        them: a list of objects carrying an id and a score, or a bare object
        mapping id to score (`list_key: ""`).
        """
        shape = self._config.response
        if not shape.list_key:
            if not isinstance(body, dict):
                raise RuntimeError(
                    "expected an object mapping call id to score, got "
                    f"{type(body).__name__}"
                )
            return _numbers(body.items())

        found: Any = body
        for step in shape.list_key.split("."):
            if not isinstance(found, dict) or step not in found:
                raise RuntimeError(
                    f"the response has no {shape.list_key!r} -- top-level keys "
                    f"were: {', '.join(sorted(body)) if isinstance(body, dict) else body!r}"
                )
            found = found[step]

        if isinstance(found, dict):
            # A service that nests the id -> score object under a key.
            return _numbers(found.items())
        if not isinstance(found, list):
            raise RuntimeError(
                f"{shape.list_key!r} holds {type(found).__name__}, not a list"
            )
        return _numbers(
            (row.get(shape.id_key), row.get(shape.score_key))
            for row in found
            if isinstance(row, dict)
        )

    def _usable(self, scores: dict[str, float], asked: set[str]) -> dict[str, float]:
        """Keep only ids this batch asked about -- see the module docstring."""
        surplus = len(scores) - sum(1 for key in scores if key in asked)
        if surplus:
            logger.info(
                "scoring service returned %d id(s) that were not asked for", surplus,
                extra={"event": "scoring.unknown_ids", "count": surplus},
            )
        return {key: value for key, value in scores.items() if key in asked}


def _numbers(pairs: Any) -> dict[str, float]:
    """Coerce (id, score) pairs, skipping anything that is not a number.

    A null score is a service saying "no opinion about this call", which is a
    different thing from zero and must not become one.
    """
    out: dict[str, float] = {}
    for key, value in pairs:
        if key is None or isinstance(value, bool) or not isinstance(value, int | float):
            continue
        out[str(key)] = float(value)
    return out


def _fill(template: Any, batch: list[str]) -> Any:
    """Substitute {{call_ids}} wherever it appears, at any depth."""
    if isinstance(template, str):
        return list(batch) if template == _PLACEHOLDER else template
    if isinstance(template, dict):
        return {key: _fill(value, batch) for key, value in template.items()}
    if isinstance(template, list):
        return [_fill(item, batch) for item in template]
    return template


def _error_body(exc: urllib.error.HTTPError, limit: int = 500) -> str:
    """The response body of a failed request, truncated to stay one log line."""
    try:
        text = exc.read().decode("utf-8", "replace").strip()
    except Exception:  # noqa: BLE001 - diagnostics must never mask the real error
        return ""
    return text[:limit] + ("..." if len(text) > limit else "")
