"""Batched, cached, rate-limited access to a call-records service.

Three mechanisms, each addressing a distinct failure of the naive approach:

  batching   many numbers per request, chunked to the service's limit
  caching    one request per unique number for the whole build, never repeated
  pacing     an adaptive limiter shared by every worker, with 429 backoff

The cache can be exact rather than range-merged because linking.search_bounds()
fixes identical time bounds for every request in a build. A number is therefore
either fetched or not; there are no partial ranges to reconcile.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC
from typing import Any

from ..domain import Call, FieldMap, Lookup
from ..errors import RateLimited, SourceError, unreachable
from ..parsing import normalize_number, parse_records
from .ratelimit import AdaptiveLimiter
from .stats import SourceStats

__all__ = ["RemoteCallSource", "SourceStats", "http_json_fetcher"]

logger = logging.getLogger("calltrees.remote")

# Your function: (numbers, lookup, since, until) -> raw record dicts.
# Raise errors.RateLimited on a 429.
FetchBatch = Callable[[Sequence[str], Lookup, float, float], Iterable[dict]]


class RemoteCallSource:
    """A CallSource backed by a remote service.

    Supply `fetch_batch`; everything else -- chunking, threading, caching,
    pacing, retry -- is handled here.
    """

    def __init__(
        self,
        fetch_batch: FetchBatch,
        fields: FieldMap = FieldMap(),
        minimal_call_length: float = 0.0,
        chunk_size: int = 50,
        max_workers: int = 4,
        max_retries: int = 6,
        limiter: AdaptiveLimiter | None = None,
        progress: Callable[[str], None] | None = None,
        maximal_call_length: float = 0.0,
    ):
        if chunk_size < 1:
            raise ValueError("chunk_size must be at least 1")

        self.fetch_batch = fetch_batch
        self.fields = fields
        self.minimal_call_length = minimal_call_length
        self.maximal_call_length = maximal_call_length
        self.chunk_size = chunk_size
        self.max_workers = max_workers
        self.max_retries = max_retries
        self.limiter = limiter or AdaptiveLimiter()
        self.progress = progress or (lambda message: None)
        self.stats = SourceStats()

        self._cache: dict[tuple[Lookup, str], list[Call]] = {}
        self._lock = threading.Lock()

    def fetch(
        self,
        numbers: Sequence[str],
        lookup: Lookup,
        since: float,
        until: float,
    ) -> dict[str, list[Call]]:
        wanted = [n for n in (normalize_number(x) for x in numbers) if n]

        with self._lock:
            self.stats.lookups += 1
            missing = sorted({n for n in wanted if (lookup, n) not in self._cache})
            self.stats.cache_hits += len(set(wanted)) - len(missing)

        if missing:
            self.stats.numbers_fetched += len(missing)
            chunks = [
                missing[i : i + self.chunk_size]
                for i in range(0, len(missing), self.chunk_size)
            ]
            self.progress(
                f"fetching {len(missing)} number(s) in {len(chunks)} request(s) "
                f"at ~{self.limiter.rate:.1f}/s"
            )
            before = self.stats.records_wrong_side
            workers = max(1, min(self.max_workers, len(chunks)))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                # Run each fetch inside a copy of the current context so logging
                # correlation ids (job_id/request_id) reach the worker threads.
                contexts = [contextvars.copy_context() for _ in chunks]
                results = pool.map(
                    lambda ctx, c: ctx.run(self._fetch_chunk, c, lookup, since, until),
                    contexts,
                    chunks,
                )
                for chunk, calls in zip(chunks, results, strict=True):
                    self._store(chunk, lookup, calls)
            self._report_wrong_side(
                lookup, self.stats.records_wrong_side - before, missing
            )

        with self._lock:
            return {n: list(self._cache.get((lookup, n), ())) for n in wanted}

    def _report_wrong_side(
        self, lookup: Lookup, discarded: int, asked: list[str]
    ) -> None:
        """Say so when a fetch came back entirely on the wrong side of the call.

        Only when NOTHING usable came back: a provider that ignores `role` and
        answers with both sides is working fine, and the surplus rows there are
        noise, not a fault. Every row discarded and none kept is different --
        it is the difference between "these numbers had no calls" and "this
        provider was asked the wrong question", and the build looks identical
        from the outside either way.
        """
        if not discarded:
            return
        with self._lock:
            kept = sum(len(self._cache.get((lookup, n), ())) for n in asked)
        if kept:
            return

        message = (
            f"provider returned {discarded} row(s) for these numbers but filed every "
            f"one with the number as the {lookup.opposite.role_noun}; a "
            f"{'up' if lookup is Lookup.TO else 'down'}-tree needs the calls where it "
            f"is the {lookup.role_noun}, so none of them could be used. Check this "
            f"provider's role_key/role_values -- role_values[0] is what gets sent "
            f"when asking for calls a number received."
        )
        self.progress(message)
        logger.warning(
            message,
            extra={
                "event": "source.wrong_side",
                "lookup": str(lookup),
                "discarded": discarded,
                "numbers": len(asked),
            },
        )

    def _fetch_chunk(
        self, chunk: list[str], lookup: Lookup, since: float, until: float
    ) -> list[Call]:
        """One request, retried through 429s with adaptive backoff."""
        for attempt in range(self.max_retries + 1):
            self.limiter.acquire()
            try:
                raw = list(self.fetch_batch(chunk, lookup, since, until))
            except RateLimited as limited:
                delay = self.limiter.on_throttle(limited.retry_after)
                if attempt == self.max_retries:
                    raise SourceError(
                        f"still rate limited after {self.max_retries} retries"
                    ) from limited
                self.progress(
                    f"429 -- backing off {delay:.1f}s, rate now "
                    f"{self.limiter.rate:.1f}/s (attempt {attempt + 1})"
                )
                self.limiter.sleep(delay)
                continue

            self.limiter.on_success()
            self.stats.requests += 1
            self.stats.records_received += len(raw)

            report = parse_records(
                raw, self.fields, self.minimal_call_length,
                maximal_call_length=self.maximal_call_length,
            )
            if report.errors:
                self.stats.records_rejected += len(report.errors)
                # Every reason with its count, not one row picked out of the
                # batch -- naming record 4 while rejecting 140 invites reading
                # it as "one row is bad", which is exactly what it does not say.
                self.progress(
                    f"{len(report.errors)} of {len(raw)} record(s) rejected -- "
                    f"{report.why()}"
                )
            return report.calls

        return []

    def _store(self, chunk: list[str], lookup: Lookup, calls: list[Call]) -> None:
        """File results under the number they belong to.

        Numbers with no results are cached as empty, so a fruitless lookup is
        never repeated. Calls the service volunteered for numbers we did not
        ask about are discarded, so the cache never holds a partial answer.

        A discarded row is counted separately when it is about a number we DID
        ask about, on the other side of the call. That is the signature of a
        provider whose `role` vocabulary does not mean what this source thinks
        it means: the request reached the data, the data came back, and every
        row of it answers the opposite question. Dropping those silently turns
        a misconfigured provider into an empty forest with nothing to go on,
        which is the one failure this package refuses to have.
        """
        grouped: dict[str, list[Call]] = {number: [] for number in chunk}
        asked = set(chunk)
        wrong_side = 0
        for call in calls:
            key = call.party(lookup)
            if key in grouped:
                grouped[key].append(call)
            elif call.party(lookup.opposite) in asked:
                wrong_side += 1

        with self._lock:
            self.stats.records_wrong_side += wrong_side
            for number, found in grouped.items():
                self._cache[(lookup, number)] = sorted(found)


# Placeholders a body_template may use, filled per request. The {{...}} syntax
# is deliberately distinct from the registry's load-time ${ENV_VAR} expansion,
# so a template can carry both a static token and these dynamic values.
#
# Every key of the `values` dict below belongs in here. `circle` was documented
# and passed but missing from the pattern, so `{{circle}}` reached the provider
# as those nine literal characters -- a filter that reads as a filter and is
# not one. Adding a value without adding it here does that again.
_PLACEHOLDER = re.compile(
    r"\{\{(numbers|since|until|role|exclude|circle"
    r"|min_call_length|max_call_length)\}\}"
)


def _format_time(epoch: float, time_format: str) -> object:
    """Render a bound the way the service wants it in the request body.

    "epoch"    -> seconds as a number (the default, unchanged behaviour)
    "epoch_ms" -> integer milliseconds
    "iso"      -> ISO 8601 UTC string, e.g. "2026-07-20T12:00:00+00:00"
    """
    if time_format == "epoch":
        return epoch
    if time_format == "epoch_ms":
        return int(epoch * 1000)
    if time_format == "iso":
        from datetime import datetime

        return datetime.fromtimestamp(epoch, UTC).isoformat()
    raise SourceError(f"unknown time_format {time_format!r}")


def _fill_template(node: object, values: dict[str, object]) -> object:
    """Substitute ${...} placeholders through an arbitrary JSON structure.

    A string that is EXACTLY a placeholder is replaced by the real typed value
    -- so `"${numbers}"` becomes a JSON array, not the text "['+1...']". A
    placeholder embedded in a longer string is substituted as text.
    """
    if isinstance(node, str):
        whole = _PLACEHOLDER.fullmatch(node)
        if whole:
            return values[whole.group(1)]
        return _PLACEHOLDER.sub(lambda m: str(values[m.group(1)]), node)
    if isinstance(node, dict):
        return {key: _fill_template(value, values) for key, value in node.items()}
    if isinstance(node, list):
        return [_fill_template(item, values) for item in node]
    return node


def _extract_records(
    body: Any, records_path: str | None, records_key: str, url: str
) -> list[Any]:
    """Pull the records array out of the response.

    `records_path` walks nested objects by a dotted path ("hits.rows"); without
    it, a top-level list is taken as-is and a top-level `records_key` is
    unwrapped -- the original one-level behaviour.
    """
    if records_path:
        node = body
        for key in records_path.split("."):
            if not isinstance(node, dict) or key not in node:
                raise SourceError(
                    f"records_path {records_path!r} not found in response from {url}"
                )
            node = node[key]
        if not isinstance(node, list):
            raise SourceError(f"records_path {records_path!r} is not a list, from {url}")
        return list(node)
    if isinstance(body, list):
        return list(body)
    if isinstance(body, dict) and records_key in body:
        return list(body[records_key])
    raise SourceError(f"unexpected response shape from {url}")


def http_json_fetcher(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    numbers_key: str = "numbers",
    role_key: str = "role",
    role_values: tuple[str, str] = ("receiver", "caller"),
    since_key: str = "start_after",
    until_key: str = "start_before",
    records_key: str = "records",
    body_template: dict[str, Any] | None = None,
    time_format: str = "epoch",
    records_path: str | None = None,
    exclude: Sequence[str] = (),
    circle: Sequence[str] = (),
    min_call_length: float = 0.0,
    max_call_length: float = 0.0,
) -> FetchBatch:
    """Build a fetch_batch that POSTs JSON, using only the standard library.

    Written against urllib rather than requests so the package has no
    third-party dependencies and runs on a bare Python install.

    Two ways to match your service's payload:

    * Leave `body_template` unset and the request is a flat object whose four
      keys you rename with numbers_key / role_key / since_key / until_key.
    * Set `body_template` to the exact JSON your service expects, using these
      placeholders wherever the values belong, nested to any depth:
        {{numbers}}          the batch of numbers to look up (a JSON array)
        {{role}}             "receiver"/"caller" -- which side {{numbers}} are on
        {{since}} {{until}}  the time bounds (rendered per `time_format`)
        {{exclude}}          numbers to filter out server-side (a JSON array)
        {{circle}}           when set, only calls whose OTHER party is in this
                             array matter (a JSON array; empty = no restriction)
        {{min_call_length}}  drop calls shorter than this many seconds
        {{max_call_length}}  drop calls longer than this many seconds (0 = no
                             ceiling, which is the normal case)
      `records_path` says where the records array sits in the response (dotted,
      e.g. "data.rows"). {{exclude}}, {{circle}} and the two length bounds are
      also enforced by the builder, so a source that ignores them still yields
      correct trees -- honouring them just returns fewer wasted rows.
    """

    def fetch(numbers: Sequence[str], lookup: Lookup, since: float, until: float):
        role = role_values[0] if lookup is Lookup.TO else role_values[1]
        if body_template is not None:
            values: dict[str, object] = {
                "numbers": list(numbers),
                "since": _format_time(since, time_format),
                "until": _format_time(until, time_format),
                "role": role,
                "exclude": list(exclude),
                "circle": list(circle),
                "min_call_length": min_call_length,
                "max_call_length": max_call_length,
            }
            payload = _fill_template(body_template, values)
        else:
            payload = {
                numbers_key: list(numbers),
                role_key: role,
                since_key: _format_time(since, time_format),
                until_key: _format_time(until, time_format),
            }
        sent = json.dumps(payload)
        logger.debug(
            "provider request: %s (%d number(s))", url, len(numbers),
            extra={"event": "provider.request", "provider_url": url,
                   "numbers": len(numbers), "request_body": sent},
        )
        request = urllib.request.Request(
            url,
            data=sent.encode("utf-8"),
            headers={"Content-Type": "application/json", **(headers or {})},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                retry = exc.headers.get("Retry-After") if exc.headers else None
                logger.warning(
                    "rate limited by %s (Retry-After=%s)", url, retry,
                    extra={"event": "provider.throttled", "provider_url": url,
                           "http_status": 429, "retry_after": retry},
                )
                raise RateLimited(_retry_after(exc)) from None
            # The response body is where the service says WHY it refused. It
            # goes in the message (the crucial "why") and in structured fields
            # (request_body / response_body) so a 400 is never undebuggable.
            answer = _error_body(exc)
            logger.error(
                "provider %s %s from %s: %s",
                exc.code, exc.reason, url, answer or "(no response body)",
                extra={"event": "provider.error", "provider_url": url,
                       "http_status": exc.code, "request_body": sent,
                       "response_body": answer},
            )
            message = f"{exc.code} from {url}: {exc.reason}"
            if answer:
                message += f" -- service says: {answer}"
            raise SourceError(message) from None
        except urllib.error.URLError as exc:
            logger.error(
                "cannot reach %s: %s", url, exc.reason,
                extra={"event": "provider.unreachable", "provider_url": url,
                       "error": str(exc.reason)},
            )
            raise SourceError(unreachable(url, exc.reason)) from None

        return _extract_records(body, records_path, records_key, url)

    return fetch


def _error_body(exc: urllib.error.HTTPError, limit: int = 500) -> str:
    """The response body of a failed request, truncated to stay one log line."""
    try:
        text = exc.read().decode("utf-8", "replace").strip()
    except Exception:  # noqa: BLE001 - diagnostics must never mask the real error
        return ""
    return text[:limit] + ("..." if len(text) > limit else "")


def _retry_after(exc: urllib.error.HTTPError) -> float | None:
    """Read Retry-After when present; the header is seconds or an HTTP date."""
    raw = exc.headers.get("Retry-After") if exc.headers else None
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        from datetime import datetime
        from email.utils import parsedate_to_datetime

        try:
            when = parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        return max(0.0, (when - datetime.now(UTC)).total_seconds())
