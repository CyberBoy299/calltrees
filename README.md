# calltrees

Build **call trees** from call detail records (CDRs): chains of calls linked in
time that either converge on a number — who fed into it — or diverge from one —
how something spread outward.

- **One entry point.** `python src/main.py` serves the HTTP API and the web UI.
- **Connect your own providers by config.** Point it at your CDR providers in a
  JSON file — each with its own field names and request shape — no code changes.
- **Built for rate-limited providers.** Batched, cached, adaptively paced.
- **Offline by design.** The HTML output inlines everything; nothing fetches a CDN.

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
pip install -r requirements.txt -r requirements-dev.txt

cp config/providers.example.json config/providers.json   # point it at your providers
cd frontend && npm install && npm run build && cd ..   # builds the UI
```

## Running

One entry point — `src/main.py`. One process serves the API *and* the web UI:

```bash
python src/main.py             # UI + API on :8000, API docs at /docs
```

Everything configurable is an environment variable (all optional):
`CALLTREES_HOST`, `CALLTREES_PORT`, `CALLTREES_REGISTRY`,
`CALLTREES_LOG_LEVEL` (`debug` logs every outgoing provider request body),
`CALLTREES_LOG_FORMAT` (`json` for Filebeat → Elastic) — full list in
`docs/service.md`.

For frontend development with hot reload, run vite alongside instead:

```bash
python src/main.py                           # API on :8000
cd frontend && npm run dev                   # UI on :5173, proxies /api
```

**Everything in one go, docker:**

```bash
docker compose up --build      # UI on :8080, API proxied under /api
```

**The tests:**

```bash
PYTHONPATH=src pytest tests -q     # engine + API in one suite
```

**Sample data**, to try it before wiring a real provider:

```bash
python -c "import json, sys; sys.path.insert(0, 'src'); \
  from calltrees.engine.sampledata import build_sample; \
  json.dump(build_sample(), open('records.json', 'w'))"
```

then point a registry entry of type `file` at `records.json` (the
`local-sample` entry in `config/providers.example.json` shows the shape) and
build from the UI with seeds `+15550100001`, range
`2026-07-20T11:55:00Z`–`12:05:00Z`, window `300`.

## Connecting your providers

This is the point of the tool: run it on an internal network and query your own
CDR providers, each with its own field names and request shape.

**Providers are configuration, not code.** Each entry in `config/providers.json`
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

If a provider expects a **nested** request body rather than a flat object, give
it a `body_template` — the exact JSON it wants, with `{{numbers}}`, `{{since}}`,
`{{until}}`, `{{role}}` placeholders dropped wherever they belong, plus
`time_format` (`epoch` / `epoch_ms` / `iso`) and `records_path` for where the
records sit in the response. Full details and examples in `docs/service.md`.

If one database is reached through several endpoints **partitioned by phone
prefix** (endpoint A for `+1…`, endpoint B for the rest), give the provider
`routes` instead of a `source` — each route names its `prefixes` and `source`,
sharing one `fields` mapping. A single build then routes each number to its
endpoint as the tree crosses prefixes. See "One provider, partitioned by
prefix" in `docs/service.md`.

When a provider rejects a request, the job fails with the provider's own
explanation (its response body, not just the status line). Logs are structured
for production: set `CALLTREES_LOG_FORMAT=json` (the docker default) for one
JSON object per line that Filebeat ships straight to Elasticsearch, with a
`job_id` on every record so a failed build is one filter to investigate. See
"Logs" in `docs/service.md`.

Builds run as **async jobs**: `POST /api/builds` validates immediately and
returns a job id; poll `GET /api/builds/{id}` (or subscribe to `/stream` for
live progress), then fetch `/result?format=html|json|csv|dot|tree|unicode`.
Interactive API docs at `/docs`. Details: `docs/service.md` and
`frontend/README.md`.

## The parameters

| Parameter | Meaning |
|---|---|
| `start_time`, `end_time` | Search range. Root calls are those overlapping `[start_time, end_time]`. A wide range can surface several unrelated trees per seed, not just one. |
| `time_difference_between_calls` | Linking window, seconds — the max gap between consecutive calls in a chain. Independent of the range: it does not widen or narrow root search, and the range does not loosen it. |
| `phone_numbers_expansion` | Seed numbers: tree **sinks** when up, **sources** when down. |
| `phone_numbers_exclude` | Deny-list: calls whose linked party is one of these are dropped, so the number never enters or expands a tree. |
| `is_tree_up` | `true` = many callers → one (backwards). `false` = one → many (forwards). |
| `max_layers` | Expansion **steps**. A tree has `max_layers + 1` tiers of calls. |
| `minimal_call_length` | Drop calls shorter than this, seconds. |
| `fan_out_limit` | Max children per node. Guards against hub numbers. |
| `minimal_tree_layers` | Keep only trees reaching this many expansion **steps**, same units as `max_layers`. `0` keeps every tree. |
| `minimal_tree_width` | Keep only trees with this many calls in their widest tier. A straight chain is width 1. `0` keeps every tree. |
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

## Working against a rate-limited provider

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
just under the real ceiling without being told what it is. And because the
limiter is shared **per provider across concurrent builds**, several jobs
hitting the same provider at once cannot collectively exceed its ceiling.

You configure all of this per provider in the registry (`chunk_size`,
`start_rate`, `max_rate`, `max_workers`) — see
[Connecting your providers](#connecting-your-providers). The knobs map onto the
`RemoteCallSource` the service builds for you; if a provider's request body is
more than payload-key renaming can express, give it a `body_template`, and if it
differs by even more, write a `fetch_batch` (contract documented on
`RemoteCallSource` in `src/calltrees/engine/sources/remote.py`: take a list of
numbers, return records for all of them, raise `RateLimited` on a 429).

## Output formats

Fetch a finished build as `?format=` on the result endpoint — `tree` (default),
`unicode`, `json`, `csv`, `dot`, or `html`.

- **html** — interactive, four views over the same forest. One file, no external
  requests. This is what the web UI embeds.
- **csv** — one row per call with a `parent_call_id`, for pivoting in a spreadsheet.
- **dot** — Graphviz, if you want to lay the forest out properly.

### Reading the HTML view

| View | For |
|---|---|
| **Tree** | Exact detail, one call per line. Collapsible; collapsed parents show how many calls and how many layers are folded underneath. |
| **Graph** | Branching shape as a node-link diagram, one column per layer, drawn as SVG. Where a hub fanning out or a chain running deep is obvious at a glance. |
| **Timeline** | When each call happened, against a shared axis. |
| **Table** | Every call as sortable rows, including the gap column. |

Two things run through all four:

- **The gap** — seconds between a call and the parent it extends, which is the
  quantity [the linking rule](#how-two-calls-link) actually tests. Shown on tree
  rows, on graph edges, and as a table column. **Overlaps are labelled, not
  hidden**: a negative gap means the calls were concurrent, which links on
  purpose and is usually the interesting case.
- **Lineage** — click any call, in any view, to trace the chain of hops back to
  the seed. The selection survives switching views, and the chain is listed with
  the gap at every hop.

The header carries a **calls-per-layer profile** and a **width** tile — the widest
tier of any single tree, the same measure `minimal_tree_width` filters on.

## Using the engine directly

The analysis engine (`calltrees.engine`) is standard-library-only and usable
without the service — useful for a notebook or a one-off script:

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

## Known limits

- **National vs international numbers are not reconciled.** `05551234` and
  `+97255551234` stay distinct, because guessing a country code silently merges
  unrelated subscribers. Convert to E.164 before loading if your data mixes them.
- **Fan-out is unbounded unless you set `fan_out_limit`.** One call-centre number
  will otherwise expand into thousands of children.
- **`max_layers` counts steps, not tiers.** `max_layers: 4` yields five tiers.
- **`minimal_tree_layers` / `minimal_tree_width` filter the result, not the search.**
  Expansion still explores everything and the fetch count is unchanged — a tree is
  only known to be deep or wide once it is built. They make the output readable,
  not the build cheaper. `minimal_tree_layers` above `max_layers` is rejected
  rather than silently returning an empty forest.
- **Timestamps without a zone are read as UTC.**

## Architecture

The backend is a classic **layered architecture** — presentation, business
logic, data access — with one-directional dependencies. In the familiar
PL / BL / DAL vocabulary:

| Layer | Folders | What's inside |
|---|---|---|
| **Presentation (PL)** | `api/` | routes (controllers), `schemas/` (the DTOs), auth middleware, SSE progress — HTTP in/out and nothing else |
| **Business logic (BL)** | `builds/`, `jobs/`, `engine/` | `BuildService` (the use-case layer), the background job lifecycle, and the domain algorithm itself (linking rule, tree builder, metrics) |
| **Data access (DAL)** | `engine/sources/`, `registry/` | the `CallSource` implementations (file reader, HTTP client, rate limiter) and the provider connection configs |
| View rendering | `render/` | `BuildResult` → text / json / csv / dot / html |
| Cross-cutting | `settings.py`, `log.py`, `exceptions.py` | config, logging, error types |
| Composition root | `app.py` | the one place layers are constructed and wired |

The names follow the Python/FastAPI ecosystem convention (`api`, `schemas`,
services, repositories-style) rather than literal `PL/BL/DAL` folder names —
but the rules are the textbook ones:

- **PL never touches the DAL.** Routes call `BuildService`; nothing in `api/`
  imports `sources/` or knows providers exist.
- **BL depends on abstractions.** The tree builder depends on the one-method
  `CallSource` interface; the concrete file/HTTP sources implement it
  (dependency inversion — which is why `sources/` lives next to the interface
  it implements, inside `engine/`).
- **Nothing points back up.** `engine/` is standard-library-only and imports
  nothing from the layers above — the analysis stays testable without a
  server.

On disk:

```
src/main.py            the entry point -- python src/main.py runs everything below
src/calltrees/
    app.py             composition root: settings -> registry -> jobs -> routes
    settings.py        environment variables -> Settings
    log.py             logging setup
    exceptions.py      service errors, translated to HTTP statuses in api/
    api/               PL: routes, schemas, auth, SSE progress
    registry/          DAL: your providers -- how to reach each, how it names fields
    jobs/              BL: background execution -- Job, store, worker pool
    builds/            BL: one build -- pick source strategy -> run engine -> render
    engine/            BL core + DAL: parsing, linking rule, tree builder, metrics,
                       and sources/ (local, remote, rate limiting)
    render/            output formats: text, json/csv/dot, html (+ assets/)
tests/                 one pytest suite: engine + HTTP API
frontend/              React UI, talks only to the backend's /api
config/                providers.json -- the registry of your CDR providers
docs/                  why the design is the way it is
```

A request flows PL → BL → DAL and back: `POST /api/builds` → `BuildService`
resolves which provider and queues a job → the worker runs the engine, which
pulls calls through a `CallSource` → the result renders in the format the
client asks for. `docs/architecture.md` explains why the boundaries fall
where they do.

## Licence

MIT — see `LICENSE`.
