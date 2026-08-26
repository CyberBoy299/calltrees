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
from typing import Any
from urllib.parse import quote

from calltrees.engine.scores import CallLogic

from ..httpjson import post_json
from .config import PACKAGE_PLACEHOLDER, ScoringConfig

__all__ = ["CallScorer", "ScoreFetch"]

logger = logging.getLogger("calltrees.scoring")

# What a template body may interpolate. Deliberately the {{...}} spelling the
# CDR sources already use, so one convention covers both files.
_PLACEHOLDER = "{{call_ids}}"


class Parsed:
    """One response, taken apart: the numbers, and what was said about them.

    A small object rather than a widening tuple -- the three travel together
    from the parser to the batch, and a fourth thing to say about a call is a
    field here rather than another position nobody can read at the call site.
    """

    def __init__(self, scores: dict[str, float] | None = None,
                 reasons: dict[str, list[dict[str, Any]]] | None = None,
                 logics: dict[str, list[CallLogic]] | None = None):
        self.scores = scores or {}
        self.reasons = reasons or {}
        self.logics = logics or {}


class ScoreFetch:
    """What came back, and what did not.

    `scores` maps call id -> score. `error` is a human-readable reason when the
    whole attempt failed or some batches did, and `truncated` counts calls that
    were never sent because the build had more than `max_calls` of them. Both
    are reported rather than hidden: a partial scoring that looks complete is
    worse than one that says what it is missing.

    `failed` names the calls that were IN a request that failed, which is a
    different thing from a call the service answered about and had no opinion
    on -- see engine/scores.py. `reasons` carries whatever the service said
    about how it arrived at a score, when it says anything at all.
    """

    def __init__(self, scores: dict[str, float] | None = None,
                 error: str = "", truncated: int = 0,
                 failed: list[str] | None = None,
                 reasons: dict[str, list[dict[str, Any]]] | None = None,
                 logics: dict[str, list[CallLogic]] | None = None):
        self.scores = scores or {}
        self.error = error
        self.truncated = truncated
        self.failed = failed or []
        self.reasons = reasons or {}
        self.logics = logics or {}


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

    def score(self, call_ids: list[str], package_id: str = "") -> ScoreFetch:
        if not call_ids:
            return ScoreFetch()
        if not self.available():
            return ScoreFetch(error="scoring is not configured on this server")

        config = self._config
        package_id = (package_id or "").strip()
        if config.wants_package_id and not package_id:
            # Sending the literal placeholder to a real service would come back
            # as a 404 about a package called "{{package_id}}", which is a
            # worse way to learn this than being told.
            return ScoreFetch(
                error="this scoring service is configured with "
                      f"{PACKAGE_PLACEHOLDER}, so the build needs a package id"
            )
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
        reasons: dict[str, list[dict[str, Any]]] = {}
        logics: dict[str, list[CallLogic]] = {}
        failures: list[str] = []
        unjudged: list[str] = []
        for start in range(0, len(wanted), config.batch_size):
            batch = wanted[start : start + config.batch_size]
            try:
                answer = self._one_batch(batch, asked, package_id)
            except Exception as exc:  # noqa: BLE001 -- see the module docstring
                logger.warning(
                    "score batch failed: %s", exc,
                    extra={"event": "scoring.batch_error", "calls": len(batch)},
                )
                failures.append(str(exc))
                # Every call in this batch is unjudged for a REASON, not by the
                # service's choice. Naming them is what lets a view paint them
                # apart from the ones nobody had an opinion about.
                unjudged.extend(batch)
            else:
                scores.update(answer.scores)
                reasons.update(answer.reasons)
                logics.update(answer.logics)

        error = ""
        if failures and not scores:
            error = failures[0]
        elif failures:
            error = f"{len(failures)} batch(es) failed: {failures[0]}"
        return ScoreFetch(scores=scores, error=error, truncated=truncated,
                          failed=unjudged, reasons=reasons, logics=logics)

    # -- internals ---------------------------------------------------------

    def _one_batch(
        self, batch: list[str], asked: set[str], package_id: str = ""
    ) -> Parsed:
        body = self._post(self._body(batch, package_id), package_id)
        answer = self._parse(body)
        usable = self._usable(answer.scores, asked)
        return Parsed(
            usable,
            {key: rows for key, rows in answer.reasons.items() if key in usable},
            # Logics are kept for any call in the BATCH, scored or not: a rule
            # that fired on a call the service gave no overall number for is
            # still a rule that fired on it.
            {key: rows for key, rows in answer.logics.items() if key in asked},
        )

    def _body(self, batch: list[str], package_id: str = "") -> dict[str, Any]:
        shape = self._config.request
        if shape.body_template is not None:
            return _fill(_package(shape.body_template, package_id), batch)
        return {shape.ids_key: list(batch)}

    def _post(self, payload: dict[str, Any], package_id: str = "") -> Any:
        config = self._config
        return post_json(
            self._url(package_id), payload,
            # The package id reaches a header raw: a header value is not a URL
            # and percent-encoding one would send the wrong string.
            headers=_package(config.headers, package_id),
            auth_token=config.auth_token,
            timeout=config.timeout_seconds,
            logger=logger,
            event="scoring",
        )

    def _url(self, package_id: str) -> str:
        """The endpoint, with the package id percent-encoded into it.

        Quoted with `safe=""` so a package id containing a slash lands as one
        path segment rather than silently becoming two -- an id is a name, not
        a path, and a service that received half of it would answer about
        something else entirely.
        """
        url = self._config.url
        if PACKAGE_PLACEHOLDER not in url:
            return url
        return url.replace(PACKAGE_PLACEHOLDER, quote(package_id, safe=""))

    def _parse(self, body: Any) -> Parsed:
        """The response, in whatever shape this service answers in.

        Two shapes, because internal services split roughly evenly between
        them: a list of objects carrying an id and a score, or a bare object
        mapping id to score (`list_key: ""`).

        The second shape has nowhere to put anything else, so only the first
        can carry reasons or logics -- and only when the config says where.
        """
        shape = self._config.response
        if not shape.list_key:
            if not isinstance(body, dict):
                raise RuntimeError(
                    "expected an object mapping call id to score, got "
                    f"{type(body).__name__}"
                )
            return Parsed(_numbers(body.items()))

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
            return Parsed(_numbers(found.items()))
        if not isinstance(found, list):
            raise RuntimeError(
                f"{shape.list_key!r} holds {type(found).__name__}, not a list"
            )
        rows = [row for row in found if isinstance(row, dict)]
        answer = Parsed(_numbers(
            (row.get(shape.id_key), row.get(shape.score_key)) for row in rows
        ))
        for row in rows:
            call_id = row.get(shape.id_key)
            if call_id is None:
                continue
            if shape.reasons_key:
                said = _reasons(row.get(shape.reasons_key))
                if said:
                    answer.reasons[str(call_id)] = said
            if shape.logics_key:
                applied = _logics(row.get(shape.logics_key), shape)
                if applied:
                    answer.logics[str(call_id)] = applied
        return answer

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


# A view can show a handful of reasons well and a hundred not at all, and a
# service that returns a hundred is describing its own internals rather than
# answering the question. Extra rows are dropped, not truncated silently into
# something that looks complete -- the count is what a reader would compare.
_MAX_REASONS = 12


def _reasons(value: Any) -> list[dict[str, Any]]:
    """Whatever the service calls a reason, as rows a view can lay out.

    Four shapes are accepted because four are what services actually send, and
    the point of this key is that a deployment does not have to reshape its
    scorer to be understood:

        "spoke to a flagged number"        -> one row, label only
        ["flagged number", "odd hour"]     -> a row each
        {"flagged": true, "hour": "03:12"} -> label/value rows
        [{"label": ..., "weight": 0.4}]    -> passed through

    Nothing is interpreted. Values that are not scalars are stringified rather
    than dropped, because a reason nobody can read still says one exists.
    """
    if value is None or value == "" or value == [] or value == {}:
        return []
    if isinstance(value, str):
        return [{"label": value}]
    if isinstance(value, dict):
        rows = [_reason_row({"label": key, "value": item})
                for key, item in value.items()]
        return rows[:_MAX_REASONS]
    if isinstance(value, list):
        rows = []
        for item in value:
            if isinstance(item, dict):
                rows.append(_reason_row(item))
            elif item is not None:
                rows.append({"label": _scalar(item)})
        return rows[:_MAX_REASONS]
    return [{"label": _scalar(value)}]


def _reason_row(row: dict[str, Any]) -> dict[str, Any]:
    """One reason object, flattened to scalars a renderer can put in a cell."""
    return {str(key): _scalar(item) for key, item in row.items() if item is not None}


def _scalar(value: Any) -> Any:
    if isinstance(value, bool | int | float | str):
        return value
    return json.dumps(value, ensure_ascii=False)


# A call with two hundred named rules against it is a service describing its
# own internals rather than answering the question. Extra rows are dropped, and
# the count of what fired is what a reader would compare anyway.
_MAX_LOGICS = 40

# Spellings that mean "what this logic is called" and "what it scored", tried
# after the configured key. A service that already agrees with one of these
# needs no config at all -- which is the difference between a feature you can
# turn on this afternoon and one that waits for a config review.
_LOGIC_NAMES = ("logic", "name", "id", "rule", "logic_id", "logic_name")
_LOGIC_SCORES = ("score", "value", "weight", "points")


def _logics(value: Any, shape: Any) -> list[CallLogic]:
    """The rules applied to one call, in whatever shape the service sends them.

    Three shapes are accepted, because three are what services actually send:

        [{"logic": "night-hours", "score": 12}]     rows, the normal case
        {"night-hours": 12, "flagged-peer": 40}     a bare name -> score object
        ["night-hours", "flagged-peer"]             names alone, no numbers

    The third is a flag rather than a weight, and its score stays None rather
    than becoming zero -- a rule that fired without a number has not scored
    nothing, it has not scored.
    """
    if value is None or value == "" or value == [] or value == {}:
        return []

    rows: list[CallLogic] = []
    if isinstance(value, dict):
        # name -> score. A nested object under a name is treated as a row so a
        # service can grow one without changing shape.
        for name, item in value.items():
            if isinstance(item, dict):
                found = _logic_row({**item, shape.logic_name_key: name}, shape)
                if found is not None:
                    rows.append(found)
            else:
                rows.append(CallLogic(name=str(name), score=_one_number(item)))
        return rows[:_MAX_LOGICS]

    if not isinstance(value, list):
        return [CallLogic(name=_scalar_text(value))]

    for item in value:
        if isinstance(item, dict):
            found = _logic_row(item, shape)
            if found is not None:
                rows.append(found)
        elif item is not None:
            rows.append(CallLogic(name=_scalar_text(item)))
    return rows[:_MAX_LOGICS]


def _logic_row(row: dict[str, Any], shape: Any) -> CallLogic | None:
    """One logic object. Nameless rows are dropped: a score with nothing to
    call it explains nothing, and inventing a name for it would be worse."""
    name_key = _first_present(row, shape.logic_name_key, _LOGIC_NAMES)
    if name_key is None:
        return None
    score_key = _first_present(row, shape.logic_score_key, _LOGIC_SCORES)
    name = _scalar_text(row[name_key])
    if not name:
        return None
    return CallLogic(
        name=name,
        score=_one_number(row[score_key]) if score_key else None,
        # Everything the row carried beyond its name and its score, so a
        # threshold or a matched value reaches the screen unasked.
        fields=tuple(
            (str(key), _scalar_text(item))
            for key, item in row.items()
            if key not in (name_key, score_key) and item is not None
            and _scalar_text(item)
        ),
    )


def _first_present(row: dict[str, Any], configured: str, fallbacks) -> str | None:
    if configured and configured in row:
        return configured
    for name in fallbacks:
        if name in row:
            return name
    return None


def _one_number(value: Any) -> float | None:
    """A number, or None. A bool is not a number -- see `_numbers`."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _scalar_text(value: Any) -> str:
    return "" if value is None else str(_scalar(value)).strip()


def _package(template: Any, package_id: str) -> Any:
    """Substitute {{package_id}} INSIDE strings, wherever they appear.

    Unlike `{{call_ids}}`, which replaces a whole value with an array, this one
    is a text substitution: a package id is a piece of a string, so
    `"/v2/{{package_id}}/score"` and `"pkg-{{package_id}}"` both work.
    """
    if not package_id:
        return template
    if isinstance(template, str):
        return template.replace(PACKAGE_PLACEHOLDER, package_id)
    if isinstance(template, dict):
        return {key: _package(value, package_id) for key, value in template.items()}
    if isinstance(template, list):
        return [_package(item, package_id) for item in template]
    return template


def _fill(template: Any, batch: list[str]) -> Any:
    """Substitute {{call_ids}} wherever it appears, at any depth."""
    if isinstance(template, str):
        return list(batch) if template == _PLACEHOLDER else template
    if isinstance(template, dict):
        return {key: _fill(value, batch) for key, value in template.items()}
    if isinstance(template, list):
        return [_fill(item, batch) for item in template]
    return template
