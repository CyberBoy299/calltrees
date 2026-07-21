# calltrees

Build **call trees** from call detail records (CDRs): chains of calls linked in
time that either converge on a number — who fed into it — or diverge from one —
how something spread outward.

- **Offline by design.** The HTML output inlines everything; nothing fetches a CDN.
- **Built for rate-limited services.** Batched, cached, adaptively paced.
- **Library, CLI, HTTP service and web UI** in one repo, sharing one implementation.

```
+15550100002 → +15550100001  [12:00:00-12:02:00, 120s]  #c001
├── +15550100004 → +15550100002  [11:50:00-11:56:00, 360s]  #c003
│   └── +15550100007 → +15550100004  [11:40:00-11:47:00, 420s]  #c006
│       └── +15550100009 → +15550100007  [11:30:00-11:38:00, 480s]  #c008
└── +15550100005 → +15550100002  [11:58:00-11:59:30, 90s]  #c004
    └── +15550100008 → +15550100005  [11:51:00-11:54:00, 180s]  #c007
```

## Install

Once, from the repo root:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

That puts the `calltrees` command on your PATH; everything below runs by name,
no flags or environment variables needed.

## Running

**The CLI** — build a tree from a file of records and open the result:

```bash
calltrees sample --out records.json      # synthetic data, to try it out

calltrees build records.json \
    --start-time 2026-07-20T11:55:00Z \
    --end-time 2026-07-20T12:05:00Z \
    --window 300 \
    --seeds +15550100001 \
    --is-tree-up \
    --max-layers 4 \
    --minimal-call-length 30 \
    --format html --out trees.html
```

Open `trees.html` — an interactive tree, a timeline, and a table, in one
self-contained file.

**The app** — one process serves the API *and* the web UI:

```bash
cp config/services.example.json config/services.json   # once; point it at your providers
cd frontend && npm install && npm run build && cd ..   # once; builds the UI

calltrees               # UI + API on :8000, API docs at /docs
```

Bare `calltrees` is shorthand for `calltrees serve`; use the long form for
flags (`--port`, `--host`, `--registry`).

For frontend development with hot reload, run vite alongside instead:

```bash
calltrees serve                              # API on :8000
cd frontend && npm run dev                   # UI on :5173, proxies /api
```

**Everything in one go, docker:**

```bash
docker compose up --build      # UI on :8080, API proxied under /api
```

**The tests:**

```bash
pytest tests -q                # 163 tests: core + API
```

## The parameters

| Parameter | Meaning |
|---|---|
| `start_time`, `end_time` | Search range. Root calls are those overlapping `[start_time, end_time]`. A wide range can surface several unrelated trees per seed, not just one. |
| `time_difference_between_calls` | Linking window, seconds — the max gap between consecutive calls in a chain. Independent of the range: it does not widen or narrow root search, and the range does not loosen it. |
| `phone_numbers_expansion` | Seed numbers: tree **sinks** when up, **sources** when down. |
| `is_tree_up` | `true` = many callers → one (backwards). `false` = one → many (forwards). |
| `max_layers` | Expansion **steps**. A tree has `max_layers + 1` tiers of calls. |
| `minimal_call_length` | Drop calls shorter than this, seconds. |
| `fan_out_limit` | Max children per node. Guards against hub numbers. |
| `max_call_duration` | Longest plausible call, seconds. Bounds the fetch window. |

### How two calls link

For an up-tree, child Q extends parent P when:

```
Q.receiver == P.caller       Q reaches the number that placed P
Q.start <= P.end             Q is not strictly after P
P.start - Q.end <= window    the gap is within the window
```

The gap goes **negative when the calls overlap**, so concurrent calls link
naturally — B relaying to C while still connected to A is exactly what a
cascade looks like.

Anchoring on start times instead is always *stricter* (since `Q.start <= Q.end`),
so "link if either anchor fits" reduces exactly to the test above. There is no
third case. `tests/test_linking.py` pins this.

Down-trees are the mirror image.

## Working against a rate-limited service

The naive approach — one lookup per node, depth-first — is pathological: request
count scales with tree **size**, requests are sequential, and a number on several
branches is fetched once per branch. That produces both 429s and long runtimes.

`calltrees` expands **breadth-first**, one layer at a time:

| | naive | calltrees |
|---|---|---|
| requests | one per node, sequential | `layers × ⌈numbers ÷ chunk_size⌉` |
| duplicates | re-fetched per branch | one request per number, ever |
| concurrency | none | bounded worker pool |
| on 429 | — | halve rate, jittered backoff, honor `Retry-After` |

The cache is *exact* rather than range-merged because `search_bounds()` fixes
identical time bounds for every request in a build. A number is either fetched
or it is not.

With no documented rate limit, `AdaptiveLimiter` uses **AIMD** — creep up while
succeeding, halve on every 429 — the same control law TCP uses. It converges
just under the real ceiling without being told what it is. When the HTTP
service runs several builds at once, all builds against the same provider share
**one** limiter, so parallel jobs cannot collectively exceed its ceiling.

```python
from calltrees import RemoteCallSource, AdaptiveLimiter, http_json_fetcher, build_trees

source = RemoteCallSource(
    http_json_fetcher("https://your-service/api/calls"),
    chunk_size=50,        # numbers per request — set to the service's cap
    max_workers=4,
    limiter=AdaptiveLimiter(start_rate=2.0),
)
result = build_trees(source, params)
```

If your service's payload differs, pass the `*_key` arguments to
`http_json_fetcher`, or write your own `fetch_batch` — the contract is
documented on `RemoteCallSource` in `src/calltrees/sources/remote.py`: take a
list of numbers, return records for all of them, raise `RateLimited` on a 429.

## Output formats

`--format` accepts `tree` (default), `unicode`, `json`, `csv`, `dot`, `html`.

- **html** — interactive: collapsible tree, timeline showing propagation delay,
  sortable table, live filter. One file, no external requests.
- **csv** — one row per call with a `parent_call_id`, for pivoting in a spreadsheet.
- **dot** — Graphviz, if you want to lay the forest out properly.

## Library use

```python
from calltrees import TreeParams, build_trees, LocalCallSource, load_calls
from calltrees.render import render_text

report = load_calls("records.json", minimal_call_length=30)
params = TreeParams(
    start_time="2026-07-20T11:55:00Z",
    end_time="2026-07-20T12:05:00Z",
    time_difference_between_calls=300,
    phone_numbers_expansion=["+15550100001"],
    is_tree_up=True,
    max_layers=4,
    fan_out_limit=25,
)
print(render_text(build_trees(LocalCallSource(report.calls), params)))
```

## Config files

Long invocations belong in a file, not shell history:

```bash
calltrees validate job.json     # resolve and check, without running
calltrees build --config job.json --format html
```

See `docs/configuration.md`.

## Connecting your providers

The FastAPI backend (`calltrees.service`) and the React frontend (`frontend/`)
run calltrees on an internal network against your own CDR providers — see
[Running](#running) above for the commands.

**Providers are configuration, not code.** Each entry in `config/services.json`
pairs how to reach a provider with how *that provider* names its fields, so
several services returning the same kind of rows under different key names all
work unchanged — and per-provider `chunk_size` / `start_rate` / `max_rate`
tune the batching and pacing to each provider's rate limit:

```json
"billing-cdr": {
  "source": {
    "type": "http",
    "url": "https://billing.internal/v2/cdr/search",
    "headers": { "X-Api-Key": "${BILLING_TOKEN}" },
    "chunk_size": 200, "start_rate": 4.0, "max_rate": 8.0
  },
  "fields": { "call_id": "cdr_ref", "caller": "calling_party",
              "receiver": "called_party", "start": "connect_time",
              "end": "disconnect_time" }
}
```

`${ENV_VAR}` is substituted from the environment at startup, so tokens never
live in the file. Adding or re-pointing a provider is a config edit plus a
restart.

Builds run as **async jobs**: `POST /api/builds` validates immediately and
returns a job id; poll `GET /api/builds/{id}` (or subscribe to `/stream` for
live progress), then fetch `/result?format=html|json|csv|dot|tree|unicode`.
Interactive API docs at `/docs`. Details: `docs/service.md` and
`frontend/README.md`.

## Known limits

- **National vs international numbers are not reconciled.** `05551234` and
  `+97255551234` stay distinct, because guessing a country code silently merges
  unrelated subscribers. Convert to E.164 before loading if your data mixes them.
- **Fan-out is unbounded unless you set `fan_out_limit`.** One call-centre number
  will otherwise expand into thousands of children.
- **`max_layers` counts steps, not tiers.** `--max-layers 4` yields five tiers.
- **Timestamps without a zone are read as UTC.**

## Layout

```
src/calltrees/
    models.py      domain types, no I/O
    parsing.py     records → Calls, with per-record error reporting
    linking.py     the temporal rule — pure, and the analytical core
    builder.py     breadth-first expansion
    metrics.py     summary statistics
    sources/       local, remote, adaptive rate limiting
    render/        text, json/csv/dot, html
    assets/        viewer.js + template.html (inlined into HTML output)
    service/       FastAPI backend: registry, jobs, builds, api
tests/             one pytest suite: core + HTTP API
frontend/          React UI, talks only to the backend's /api
config/            services.json — the registry of your CDR services
docs/              why the design is the way it is
```

`docs/architecture.md` explains why the boundaries fall where they do.

## Licence

MIT — see `LICENSE`.
