# Architecture

Why the boundaries fall where they do.

The package reads in pipeline order from the entry point: `backend/src/main.py` runs
uvicorn on `calltrees/app.py` (the composition root), which wires `api/` (HTTP
in/out) -> `registry/` (which provider) -> `jobs/` (background execution) ->
`builds/` (one build, end to end) -> `engine/` (the analysis below) ->
`render/` (output formats). This page is about the engine.

## Dependency direction (inside the engine)

```
models ──▶ parsing ──▶ sources ──▶ builder ──▶ metrics ──▶ render
   │                                  ▲                       │
   └──────────── linking ─────────────┘                       │
                                         config ──▶ service ──┘
```

Nothing points back up. `models` and `linking` import nothing from the package
except each other's types, so the analytical core can be reasoned about — and
tested — without touching a file or a socket.

## The layers

**`models`** — `Call`, `TreeNode`, `Tree`, `TreeParams`, `FieldMap`, `Lookup`.
Pure data. A `Tree` holds a LIST of roots: root calls within the linking window
of one another are one episode, so one tree.
`Call` is ordered by `(start, end, call_id)`, which is what makes output
deterministic regardless of the order a source returns rows in.

**`parsing`** — records → `Call`s. Returns a `ParseReport` carrying rejects
alongside successes rather than raising on the first bad row. A silently
shrinking dataset is the hardest bug to notice in this domain, so rejection is
always counted and reportable.

**`linking`** — the temporal predicate, `search_bounds`, and nothing else. This
is the analytical core; everything else is plumbing. It is pure, so
`tests/test_linking.py` can hammer the boundary conditions directly.

**`sources`** — where calls come from, behind a one-method interface. The
builder cannot tell memory from a rate-limited service, which is what lets
`LocalCallSource` serve as the reference implementation a remote source must
agree with.

**`builder`** — breadth-first expansion. Knows about layers, cycles, and the
fan-out cap. Knows nothing about HTTP or output.

**`metrics`** / **`render`** — read-only consumers of a `BuildResult`. Every
renderer has the same shape (`BuildResult → str`), so the service treats them
uniformly.

## Why breadth-first

The obvious traversal is depth-first: at each node, look up the next number.
Against a remote service that is pathological — request count scales with tree
**size**, requests are strictly sequential, and a number appearing on several
branches is fetched once per branch.

Expanding a whole layer at once turns that into one batched request per layer.
Requests then scale with `max_layers`, not with the size of the result.

## Why the cache can be exact

`search_bounds()` computes the widest time range any call in the forest could
occupy, **before** the first request:

```
reach = max_layers × (window + max_call_duration) + max_call_duration
```

Every fetch in a build then uses identical bounds. That is the whole trick: a
number is either fetched or it is not, so the cache needs no interval
arithmetic and no partial-range merging. Change the bounds per request and you
inherit range-merge logic and its bugs.

## Why AIMD

A fixed rate limit needs a number nobody has. Additive-increase /
multiplicative-decrease finds it empirically — creep up while succeeding, halve
on every 429. It is TCP congestion control, and it converges just under the real
ceiling without being told what the ceiling is.

Jitter on the backoff is not decoration: without it, every worker that got a 429
retries at the same instant and trips the limit again in lockstep.

## Why the viewer is one file, shared

`assets/viewer.js` is the single source of rendering. `render/html.py` inlines
it to produce a self-contained page; the React frontend embeds that page in an
iframe rather than keeping a renderer of its own. Nothing has a second copy.

The output has no external references at all — no CDN, no fonts, no XHR —
because the environments this runs in cannot reach the internet, and a chart
that silently fails to load is worse than no chart.

## Testing strategy

| Suite | Covers |
|---|---|
| `test_linking.py` | boundary conditions of the predicate — the sharpest tests |
| `test_builder.py` | shape, filters, direction, cycles, fan-out, determinism |
| `test_sources.py` | indexing, pacing, batching, caching, 429 retry — fake clock |
| `test_parsing.py` | timestamps, normalisation, error reporting, file shapes |
| `test_render.py` | every format; HTML asserted to be self-contained |
| `test_api.py` | the HTTP API end to end, against the same sample data |

The fixture is a planted cascade plus four decoys, **each rejected for a
different reason**. A dataset where everything fails the same way cannot
distinguish a filter bug from a linking bug.
