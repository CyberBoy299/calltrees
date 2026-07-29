"""Benchmark calltrees builds: run a suite of cases, save results, compare runs.

Made for performance testing against the real providers on an internal
network, so it is standard library only -- copy it anywhere Python 3.11+
runs, no installs.

Usage:

    # Run every case in the file against a deployment, save the measurements
    python tools/bench.py run config/bench-cases.example.json -o baseline.json \
        --base-url http://calltrees.internal:8000 --label "v1.3 (pre-circle)"

    # Same cases against another deployment / version
    python tools/bench.py run config/bench-cases.example.json -o current.json \
        --base-url http://localhost:8000 --label "working tree"

    # Side-by-side: runtime and query deltas, and whether the OUTPUT matches
    python tools/bench.py compare baseline.json current.json

The cases file is JSON:

    {
      "base_url": "http://localhost:8000",   // default; --base-url overrides
      "repeat": 3,                           // reps per case; --repeat overrides
      "cases": [
        {
          "name": "deep-chain",
          "description": "why this case exists (optional)",
          "request": { "provider": "...", "params": { ... } }   // POST /api/builds body
        }
      ]
    }

Comparing two VERSIONS of the service: run the old build on one port and the
new one on another (or use two deployments), point `run` at each, then
`compare`. Output equality is checked per case -- a speedup that changes the
result is a regression, not a win, and is flagged loudly.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

POLL_SECONDS = 0.25


# ---------------------------------------------------------------------------
# HTTP (stdlib only)
# ---------------------------------------------------------------------------


class Client:
    def __init__(self, base_url: str, api_key: str | None, timeout: float):
        self.base = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:500]
            raise BenchError(f"{exc.code} from {path}: {detail}") from None
        except urllib.error.URLError as exc:
            raise BenchError(f"cannot reach {self.base}: {exc.reason}") from None

    def health(self) -> dict:
        return self._call("GET", "/api/health")

    def create_build(self, payload: dict) -> str:
        return self._call("POST", "/api/builds", payload)["id"]

    def get_build(self, job_id: str) -> dict:
        return self._call("GET", f"/api/builds/{job_id}")


class BenchError(Exception):
    pass


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------


def run_case(client: Client, request: dict, job_timeout: float) -> dict:
    """One build, waited to completion. Returns the measurements of one rep."""
    posted = time.monotonic()
    job_id = client.create_build(request)
    deadline = time.monotonic() + job_timeout
    while True:
        view = client.get_build(job_id)
        if view["status"] in ("done", "error"):
            break
        if time.monotonic() > deadline:
            raise BenchError(f"job {job_id} still {view['status']} "
                             f"after {job_timeout:.0f}s")
        time.sleep(POLL_SECONDS)

    client_ms = (time.monotonic() - posted) * 1000
    if view["status"] == "error":
        return {"error": view.get("error") or "build failed", "client_ms": client_ms}

    started, finished = view.get("started_at"), view.get("finished_at")
    return {
        # Server-side build time; falls back to client wall time on servers
        # too old to report the timestamps.
        "runtime_ms": round((finished - started) * 1000, 3)
        if started and finished else round(client_ms, 3),
        "client_ms": round(client_ms, 3),
        "summary": view.get("summary"),
        "source_stats": view.get("source_stats"),
    }


def run_suite(args: argparse.Namespace) -> int:
    suite = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    base_url = args.base_url or suite.get("base_url") or "http://localhost:8000"
    repeat = args.repeat or suite.get("repeat") or 3
    client = Client(base_url, args.api_key, args.timeout)

    try:
        health = client.health()
    except BenchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    results: dict[str, Any] = {
        "label": args.label or "",
        "base_url": base_url,
        "service_version": health.get("version", "unknown"),
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "repeat": repeat,
        "cases": {},
    }
    print(f"target {base_url} (service {results['service_version']}), "
          f"{repeat} rep(s) per case\n")

    failures = 0
    for case in suite["cases"]:
        name = case["name"]
        reps: list[dict] = []
        error = None
        for _ in range(repeat):
            try:
                rep = run_case(client, case["request"], args.timeout)
            except BenchError as exc:
                error = str(exc)
                break
            if "error" in rep:
                error = rep["error"]
                break
            reps.append(rep)

        if error is not None:
            failures += 1
            results["cases"][name] = {"error": error}
            print(f"  {name:<28} FAILED: {error}")
            continue

        runtimes = [r["runtime_ms"] for r in reps]
        stats = reps[0].get("source_stats") or {}
        entry = {
            "runtime_ms": {
                "median": round(statistics.median(runtimes), 3),
                "min": round(min(runtimes), 3),
                "max": round(max(runtimes), 3),
            },
            "summary": reps[0]["summary"],
            "source_stats": stats,
            "reps": reps,
        }
        results["cases"][name] = entry
        summary = reps[0]["summary"] or {}
        print(f"  {name:<28} {entry['runtime_ms']['median']:>10.1f}ms median   "
              f"requests={stats.get('requests', '—')}  "
              f"calls={summary.get('calls', '—')}")

    Path(args.output).write_text(json.dumps(results, indent=2) + "\n",
                                 encoding="utf-8")
    print(f"\nwrote {args.output}"
          + (f"  (label: {results['label']})" if results["label"] else ""))
    return 1 if failures else 0


# ---------------------------------------------------------------------------
# compare
# ---------------------------------------------------------------------------


def _fmt_delta(old: float | None, new: float | None) -> str:
    if not old or new is None:
        return ""
    change = (new - old) / old * 100
    return f"{change:+.0f}%"


def _num(entry: dict | None, *path: str) -> Any:
    node: Any = entry
    for key in path:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


def compare(args: argparse.Namespace) -> int:
    old = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    new = json.loads(Path(args.candidate).read_text(encoding="utf-8"))

    def describe(run: dict, fallback: str) -> str:
        label = run.get("label") or fallback
        return f"{label} [service {run.get('service_version', '?')}]"

    print(f"  A: {describe(old, args.baseline)}")
    print(f"  B: {describe(new, args.candidate)}\n")

    header = (f"  {'case':<28} {'A ms':>9} {'B ms':>9} {'Δ':>6}   "
              f"{'A req':>5} {'B req':>5}   output")
    print(header)
    print("  " + "-" * (len(header) - 2))

    names = list(dict.fromkeys([*old.get("cases", {}), *new.get("cases", {})]))
    mismatches = 0
    for name in names:
        a, b = old["cases"].get(name), new["cases"].get(name)
        if a is None or b is None:
            print(f"  {name:<28} (only in {'B' if a is None else 'A'})")
            continue
        if "error" in a or "error" in b:
            side = "A" if "error" in a else "B"
            mismatches += 1
            print(f"  {name:<28} ERROR in {side}: "
                  f"{(a if side == 'A' else b)['error']}")
            continue

        a_ms = _num(a, "runtime_ms", "median")
        b_ms = _num(b, "runtime_ms", "median")
        a_req = _num(a, "source_stats", "requests")
        b_req = _num(b, "source_stats", "requests")

        same = a.get("summary") == b.get("summary")
        if same:
            output = "same"
        else:
            mismatches += 1
            sa, sb = a.get("summary") or {}, b.get("summary") or {}
            output = (f"DIFFERS (calls {sa.get('calls')}→{sb.get('calls')}, "
                      f"trees {sa.get('trees')}→{sb.get('trees')})")

        def cell(value: Any, width: int, suffix: str = "") -> str:
            return f"{value:>{width}.1f}{suffix}" if isinstance(value, (int, float)) \
                else f"{'—':>{width}}{suffix}"

        print(f"  {name:<28} {cell(a_ms, 9)} {cell(b_ms, 9)} "
              f"{_fmt_delta(a_ms, b_ms):>6}   "
              f"{a_req if a_req is not None else '—':>5} "
              f"{b_req if b_req is not None else '—':>5}   {output}")

    if mismatches:
        print(f"\n  {mismatches} case(s) differ or failed -- a faster run that "
              "changes the output is a regression, not a win.")
        return 1
    print("\n  outputs identical across every case")
    return 0


# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)

    runner = commands.add_parser("run", help="run a cases file, save results")
    runner.add_argument("cases", help="JSON cases file")
    runner.add_argument("-o", "--output", required=True, help="results file to write")
    runner.add_argument("--base-url", help="service URL (overrides the cases file)")
    runner.add_argument("--api-key", help="X-API-Key, if the deployment needs one")
    runner.add_argument("--repeat", type=int, help="reps per case (default from file, else 3)")
    runner.add_argument("--label", help="human name for this run, e.g. a version")
    runner.add_argument("--timeout", type=float, default=600.0,
                        help="per-build timeout in seconds (default 600)")
    runner.set_defaults(func=run_suite)

    comparer = commands.add_parser("compare", help="diff two results files")
    comparer.add_argument("baseline", help="results file A (the old version)")
    comparer.add_argument("candidate", help="results file B (the new version)")
    comparer.set_defaults(func=compare)

    args = parser.parse_args()
    try:
        return args.func(args)
    except (BenchError, OSError, json.JSONDecodeError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
