"""Wiring a records service into the batched fetcher.

Two ways, easiest first.

1. If your service takes JSON and returns JSON, `http_json_fetcher` already
   handles it -- just describe the payload shape.
2. If it does not, write a `fetch_batch` yourself. The contract is small:
      * take a list of numbers, return records for ALL of them in one response
      * raise RateLimited(retry_after) on a 429
      * return raw dicts; RemoteCallSource parses them through FieldMap

Everything else -- caching, chunking, pacing, backoff, retry -- is handled.

No third-party packages: urllib is used so this runs on a bare Python.
Set CALLTREES_URL and CALLTREES_TOKEN in the environment before running.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Iterable, Sequence

from calltrees import (
    AdaptiveLimiter,
    Lookup,
    RateLimited,
    RemoteCallSource,
    SourceError,
    TreeParams,
    build_trees,
    http_json_fetcher,
)
from calltrees.render import render_html, render_text

# Read from the environment; never hard-code an endpoint or a token.
URL = os.environ.get("CALLTREES_URL", "https://REPLACE-ME/api/calls")
TOKEN = os.environ.get("CALLTREES_TOKEN", "")


# --------------------------------------------------------------------------
# Option 1 -- describe the payload shape and let the built-in fetcher do it
# --------------------------------------------------------------------------

def built_in_fetcher():
    return http_json_fetcher(
        URL,
        headers={"Authorization": f"Bearer {TOKEN}"} if TOKEN else {},
        numbers_key="numbers",
        role_key="role",
        role_values=("receiver", "caller"),
        since_key="start_after",
        until_key="start_before",
        records_key="records",
    )


# --------------------------------------------------------------------------
# Option 2 -- a hand-written fetcher, for a service that does not fit
# --------------------------------------------------------------------------

def custom_fetch_batch(
    numbers: Sequence[str], lookup: Lookup, since: float, until: float
) -> Iterable[dict]:
    """One batched request. `lookup` is Lookup.TO (received) or Lookup.FROM (placed)."""
    payload = {
        "msisdns": list(numbers),                      # the batch: one round trip
        "direction": "inbound" if lookup is Lookup.TO else "outbound",
        "from": int(since),                            # bounds let the service prune
        "to": int(until),
    }
    request = urllib.request.Request(
        URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            **({"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}),
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            header = exc.headers.get("Retry-After") if exc.headers else None
            raise RateLimited(float(header) if header and header.isdigit() else None) from None
        raise SourceError(f"{exc.code} from the records service: {exc.reason}") from None
    except urllib.error.URLError as exc:
        raise SourceError(f"cannot reach the records service: {exc.reason}") from None

    return body["data"]["calls"]


def main() -> None:
    params = TreeParams(
        time_stamp="2026-07-20T12:00:00Z",
        time_difference_between_calls=300,
        phone_numbers_expansion=["+15550100001"],
        is_tree_up=True,
        max_layers=4,
        minimal_call_length=30,
        fan_out_limit=25,       # a hub number would otherwise flood the forest
    )

    source = RemoteCallSource(
        built_in_fetcher(),     # or custom_fetch_batch
        minimal_call_length=params.minimal_call_length,
        chunk_size=50,          # numbers per request -- set to the service's cap
        max_workers=4,          # chunks in flight at once
        limiter=AdaptiveLimiter(start_rate=2.0),   # ramps up, halves on 429
        progress=print,         # drop this to silence pacing logs
    )

    result = build_trees(source, params, progress=print)

    print(render_text(result))
    with open("trees.html", "w", encoding="utf-8") as handle:
        handle.write(render_html(result))

    print(
        f"\n{source.stats.as_dict()}"
        f"\nfinal rate {source.limiter.rate:.1f}/s, "
        f"{source.limiter.stats.throttles} throttle(s)"
    )


if __name__ == "__main__":
    main()
