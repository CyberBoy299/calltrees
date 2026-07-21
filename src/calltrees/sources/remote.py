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

import json
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC

from ..errors import RateLimited, SourceError
from ..models import Call, FieldMap, Lookup
from ..parsing import normalize_number, parse_records
from .ratelimit import AdaptiveLimiter

__all__ = ["RemoteCallSource", "SourceStats", "http_json_fetcher"]

# Your function: (numbers, lookup, since, until) -> raw record dicts.
# Raise errors.RateLimited on a 429.
FetchBatch = Callable[[Sequence[str], Lookup, float, float], Iterable[dict]]


@dataclass
class SourceStats:
    requests: int = 0
    cache_hits: int = 0
    numbers_fetched: int = 0
    records_received: int = 0
    records_rejected: int = 0

    def as_dict(self) -> dict:
        return dict(self.__dict__)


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
    ):
        if chunk_size < 1:
            raise ValueError("chunk_size must be at least 1")

        self.fetch_batch = fetch_batch
        self.fields = fields
        self.minimal_call_length = minimal_call_length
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
            workers = max(1, min(self.max_workers, len(chunks)))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for chunk, calls in zip(
                    chunks,
                    pool.map(lambda c: self._fetch_chunk(c, lookup, since, until), chunks),
                    strict=True,
                ):
                    self._store(chunk, lookup, calls)

        with self._lock:
            return {n: list(self._cache.get((lookup, n), ())) for n in wanted}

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

            report = parse_records(raw, self.fields, self.minimal_call_length)
            if report.errors:
                self.stats.records_rejected += len(report.errors)
                self.progress(
                    f"{len(report.errors)} record(s) rejected: {report.errors[0]}"
                )
            return report.calls

        return []

    def _store(self, chunk: list[str], lookup: Lookup, calls: list[Call]) -> None:
        """File results under the number they belong to.

        Numbers with no results are cached as empty, so a fruitless lookup is
        never repeated. Calls the service volunteered for numbers we did not
        ask about are discarded, so the cache never holds a partial answer.
        """
        grouped: dict[str, list[Call]] = {number: [] for number in chunk}
        for call in calls:
            key = call.party(lookup)
            if key in grouped:
                grouped[key].append(call)

        with self._lock:
            for number, found in grouped.items():
                self._cache[(lookup, number)] = sorted(found)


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
) -> FetchBatch:
    """Build a fetch_batch that POSTs JSON, using only the standard library.

    Written against urllib rather than requests so the package has no
    third-party dependencies and runs on a bare Python install. Adjust the
    *_key arguments to match your service's payload shape, or write your own
    fetch_batch if the shape differs more than that.
    """

    def fetch(numbers: Sequence[str], lookup: Lookup, since: float, until: float):
        payload = {
            numbers_key: list(numbers),
            role_key: role_values[0] if lookup is Lookup.TO else role_values[1],
            since_key: since,
            until_key: until,
        }
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", **(headers or {})},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise RateLimited(_retry_after(exc)) from None
            raise SourceError(f"{exc.code} from {url}: {exc.reason}") from None
        except urllib.error.URLError as exc:
            raise SourceError(f"cannot reach {url}: {exc.reason}") from None

        if isinstance(body, list):
            return body
        if isinstance(body, dict) and records_key in body:
            return body[records_key]
        raise SourceError(f"unexpected response shape from {url}")

    return fetch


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
