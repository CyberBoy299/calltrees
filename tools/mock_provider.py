"""The outside services, stubbed locally -- one of them slowly, on purpose.

`mocks/sample-records.json` wired as a `file` source is the right way to try
the tool, and it is useless for one thing: a local file answers instantly, so a
build finishes before anything can be watched. Everything about pacing,
batching, retries and — since a forest is now published layer by layer —
everything about *watching a build grow* is invisible against it.

So this serves the same records over HTTP with a delay, which is what a real
rate-limited provider feels like:

    python tools/mock_provider.py                 # :8099, ~1.2s per request
    python tools/mock_provider.py --delay 3       # slower, for a longer watch
    python tools/mock_provider.py --port 9000

Then point a provider at it (`type: "http"`, `url:
"http://127.0.0.1:8099/cdr"`) and build. Each expansion layer is one request,
so a four-layer build takes about five seconds and you see the forest arrive a
layer at a time.

It speaks the flat request shape `http_json_fetcher` sends by default --
`{"numbers": [...], "role": "receiver"|"caller", "start_after": <epoch>,
"start_before": <epoch>}` -- and answers `{"records": [...]}`.

Two routes, because two of the outside services are worth having locally:

    POST /cdr                 the CDR provider above (delayed)
    POST /score/<package_id>  the scoring service, from mocks/scores.json

The scoring route exists to make the **package id** real: a file: URL cannot
demonstrate a path parameter, and the whole point of `{{package_id}}` is that
it lands somewhere in the request. Point `config/scoring.json` at
`http://127.0.0.1:8099/score/{{package_id}}` and a build without a package id
is refused with a sentence, while one with it comes back scored. The package
the request arrived under is echoed in this server's log and in every score's
reasons, so you can see it made the trip.

Standard library only, like everything else here.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
RECORDS = ROOT / "mocks" / "sample-records.json"
SCORES = ROOT / "mocks" / "scores.json"


def _epoch(value: object) -> float | None:
    """The sample's ISO timestamps, as epoch seconds. None if unreadable."""
    if isinstance(value, int | float):
        return float(value)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        text = value.strip().replace("Z", "+00:00")
        moment = datetime.fromisoformat(text)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        return moment.timestamp()
    except ValueError:
        return None


class Handler(BaseHTTPRequestHandler):
    rows: list[dict] = []
    scores: dict[str, float] = {}
    logics: dict[str, list[dict]] = {}
    delay: float = 1.2

    def do_POST(self) -> None:  # noqa: N802 -- BaseHTTPRequestHandler's spelling
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._send(400, {"detail": "not JSON"})
            return

        path = unquote(self.path.split("?")[0])
        if path.startswith("/score"):
            self._score(body, path[len("/score"):].strip("/"))
            return
        self._cdr(body)

    def _score(self, body: dict, package: str) -> None:
        """Scores for the call ids asked about, scoped to a package id.

        The package is echoed into every reason rather than merely accepted:
        a substitution that silently went nowhere is exactly the bug this
        route exists to make visible.
        """
        wanted = list(body.get("call_ids") or [])
        found = [
            {
                "call_id": call_id,
                "score": self.scores[call_id],
                "reasons": [
                    {"label": "Scored within package", "value": package or "(none)"},
                    {"label": "Call id", "value": call_id},
                ],
                # The named rules behind the number, straight from the mock.
                "logics": self.logics.get(call_id, []),
            }
            for call_id in wanted
            if call_id in self.scores
        ]
        print(f"  score: package {package or '(none)'} · "
              f"{len(wanted):>3} asked -> {len(found):>3} answered", flush=True)
        self._send(200, {"results": found})

    def _cdr(self, body: dict) -> None:
        numbers = set(body.get("numbers") or [])
        role = body.get("role") or "receiver"
        since = _epoch(body.get("start_after"))
        until = _epoch(body.get("start_before"))

        # The delay is the whole point of this file.
        time.sleep(self.delay)

        key = "receiver" if role == "receiver" else "caller"
        found = []
        for row in self.rows:
            if row.get(key) not in numbers:
                continue
            start, end = _epoch(row.get("start_time")), _epoch(row.get("end_time"))
            # A row this stub cannot read is still returned: rejecting it here
            # would hide the parse-reject decoys the sample plants on purpose.
            if start is not None and end is not None:
                if since is not None and end < since:
                    continue
                if until is not None and start > until:
                    continue
            found.append(row)

        print(f"  {len(numbers):>3} number(s) as {role} -> {len(found):>3} record(s)",
              flush=True)
        self._send(200, {"records": found})

    def _send(self, status: int, payload: dict) -> None:
        blob = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(blob)))
        self.end_headers()
        self.wfile.write(blob)

    def log_message(self, *args: object) -> None:
        """Quiet: the one line printed per request above is the useful one."""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--delay", type=float, default=1.2,
                        help="seconds per request (default 1.2)")
    parser.add_argument("--records", default=str(RECORDS))
    parser.add_argument("--scores", default=str(SCORES))
    args = parser.parse_args()

    Handler.rows = json.loads(Path(args.records).read_text(encoding="utf-8"))
    Handler.delay = args.delay
    answers = json.loads(Path(args.scores).read_text(encoding="utf-8"))["results"]
    Handler.scores = {
        row["call_id"]: row["score"]
        for row in answers
        if isinstance(row.get("score"), int | float)
    }
    Handler.logics = {
        row["call_id"]: row["logics"] for row in answers if row.get("logics")
    }

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"mock CDR provider on http://127.0.0.1:{args.port}/cdr "
          f"({len(Handler.rows)} record(s), {args.delay}s per request)", flush=True)
    print(f"mock scoring on http://127.0.0.1:{args.port}/score/<package_id> "
          f"({len(Handler.scores)} score(s))", flush=True)
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()


if __name__ == "__main__":
    main()
