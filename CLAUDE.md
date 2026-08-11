# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

`calltrees` builds **call trees** from call detail records (CDRs): chains of calls linked in time that either converge on a number (up-tree, "who fed into it") or diverge from one (down-tree, "how it spread"). Given seed numbers and a `start_time`/`end_time` search range, it links calls into trees and renders them as text, JSON, CSV, DOT, or a self-contained interactive HTML page. A wide range can surface several unrelated trees per seed, not just one.

It ships as one Python package plus a UI: the **analysis engine + FastAPI service** (`src/calltrees`, with the analytics under `calltrees.engine` and the HTTP layers as sibling packages) and a **React frontend** (`frontend/`). The single entry point is `src/main.py`, which runs uvicorn; all runtime configuration is `CALLTREES_*` environment variables. Python dependencies live in `requirements.txt` (fastapi, uvicorn, pydantic); dev/test tools in `requirements-dev.txt`.

One hard design constraint shapes the output: **offline output.** HTML output inlines all JS/CSS; it makes no CDN, font, or XHR requests. The environments this runs in cannot reach the internet, and a chart that silently fails to load is worse than none.

## Commands

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt

PYTHONPATH=src pytest tests -q            # whole suite (core + API)
PYTHONPATH=src pytest tests -k linking    # subset

node --check src/calltrees/render/assets/viewer.js   # syntax-check the viewer

# Backend -- the one entry point (config via CALLTREES_* env vars)
cp config/providers.example.json config/providers.json   # then edit
python src/main.py                        # UI + API on :8000, /docs for API docs
CALLTREES_LOG_LEVEL=debug python src/main.py   # logs every outgoing provider body

# Frontend
cd frontend && npm install && npm run dev      # :5173, proxies /api to :8000
BACKEND_URL=http://localhost:8077 npm run dev  # point at another backend port
cd frontend && npm run build                   # after this, main.py serves the UI too

# Whole stack
docker compose up --build                      # UI on :8080, proxies /api

# Lint / types
ruff check src tests
mypy       # strict; files = src/calltrees, service excluded, per pyproject
```

CI (`.github/workflows/ci.yml`) installs requirements, runs the full pytest suite on 3.11/3.12 × ubuntu/windows, smoke-imports the app, syntax-checks the viewer, and lints (ruff enforcing, mypy tolerated).

## Architecture

The package tree reads in pipeline order — `src/main.py` → `app.py` (composition root) → `api/` → `registry/` → `jobs/` → `builds/` → `engine/` → `render/`. Inside the engine, strict one-directional dependency flow (see `docs/architecture.md`):

```
domain ──▶ parsing ──▶ sources ──▶ builder ──▶ metrics ──▶ render
   │                          ▲                                 
   └──────── linking ─────────┘   config ──▶ source_factory ────┘
```

Nothing points back up. `domain` and `linking` import nothing from the package but each other, so the analytical core can be tested without touching a file or socket.

The engine's modules (`src/calltrees/engine/`):

- **`domain.py`** — pure data: `Call`, `TreeNode`, `Tree`, `TreeParams`, `FieldMap`, `Lookup`. `Call` sorts by `(start, end, call_id)`, which is what makes output deterministic regardless of the order a source returns rows. A `Tree` holds a **list** of roots, not one.
- **`linking.py`** — the temporal predicate (`links`, `pivot`, `is_root_call`) and `search_bounds`. This is the analytical core; everything else is plumbing. Pure, and pinned hard by `test_linking.py`.
- **`parsing.py`** — records → `Call`s, returning a `ParseReport` that carries rejects alongside successes rather than raising on the first bad row. A silently shrinking dataset is the worst bug in this domain, so rejections are always counted and reportable.
- **`sources/`** — where calls come from, behind a one-method `CallSource` interface. `LocalCallSource` is the reference implementation a `RemoteCallSource` must agree with. `ratelimit.py` holds `AdaptiveLimiter`.
- **`builder.py`** — breadth-first expansion. Owns layers, fan-out cap, and the one-call-one-node invariant below. Knows nothing of HTTP or output.
- **`metrics.py` / `render/`** — read-only consumers of a `BuildResult`. Every renderer is `BuildResult → str`, so the service treats them uniformly.
- **`source_factory.py`** — `make_source(config, progress)`, the one place file-vs-http source wiring happens. The service calls it for every build; don't reintroduce a private copy.

The engine imports only the standard library; fastapi/pydantic enter in the sibling packages (`api/`, `jobs/`, `builds/`, `registry/`, `app.py`), and the engine never imports from them.

### Service and frontend

Around the engine sits the service — orchestration, nothing more, one package per responsibility: `registry/` (named CDR providers: `CdrProvider` entity in `provider.py`, `ProviderCatalog` lookup in `catalog.py`, JSON+`${ENV}` `CatalogLoader`), `jobs/` (Job entity owning its state transitions, JobStore for storage, JobExecutor for the thread pool), `builds/` (a `SourceStrategy` per data source — preset / ad-hoc / inline records — behind `BuildResolver`, a `ResultRenderer`, and the `BuildService` facade routes call), and `api/` (schemas, thin routes, `Depends()` providers in `dependencies.py`, exception→HTTP translation in `errors.py`, `ApiKeyMiddleware`, SSE stream). `app.py` is the composition root — the only place objects are constructed and wired. Routes hold no logic; failures are exceptions (`ConfigError`, `JobNotFoundError`, `ResultNotReadyError`) translated in one place. A new way of supplying calls = a new `SourceStrategy` registered in `BuildResolver.default()`.

A **routed provider** (`routes` in the catalog instead of a single `source`) partitions one database across several endpoints by phone prefix. `PresetStrategy` builds a `RoutingCallSource` (`engine/sources/routing.py`) wrapping one `RemoteCallSource` per route; the builder can't tell it apart from any other `CallSource`. Routing is a service-layer concern the engine doesn't know as config — the engine just runs a `CallSource` that happens to dispatch by prefix. Limiters are keyed per endpoint URL, so each route has its own rate budget shared across builds.

**The provider catalog is the "connect to our providers" mechanism.** Each entry in `providers.json` pairs a `SourceConfig` (transport, payload key names) with **that provider's own `FieldMap`** — which is how several in-house providers returning the same rows under different key names are supported without code changes. `${ENV_VAR}` in any string is interpolated at startup so tokens stay out of the file. Adding or re-pointing a provider is config + restart.

Builds are **async jobs**: `POST /api/builds` resolves config synchronously (so bad input is a 4xx immediately) then returns a job id; the client polls `GET /api/builds/{id}` and fetches `?format=` from `/result`. The library's existing `progress` callback feeds the job's progress buffer and the SSE stream.

**Logging** (`log.py`) is structured for Filebeat → Elastic: `CALLTREES_LOG_FORMAT=json` emits one JSON object per line via `JsonFormatter`; `text` is the dev default. Correlation is via contextvars — `job_context()` / `request_context()` set a `job_id` / `request_id` that `ContextFilter` stamps onto every record, including engine worker-thread records (the engine's `RemoteCallSource` copies the context into its thread pool). Log a new event with `extra={"event": "...", ...}` structured fields, not by interpolating into the message. `RequestLogMiddleware` logs one line per HTTP request; uvicorn's own loggers propagate to our root handler (`main.py` passes `log_config=None`) so the whole stream is one format.

The React frontend **does not reimplement the visualization** — `ResultView` fetches `format=html` and renders it in a sandboxed iframe, preserving the single-renderer principle. State lives in `App.jsx`; `api/client.js` is the only module that talks to the backend.

### Identification vs. number

`caller_name` / `receiver_name` on the wire carry the party's **identification**: free text a provider may put anything in — a person, a role, an employer, an area, or several at once. The views never call it "name"; the wire keeps that spelling because renaming it would break every `providers.json`, the `fields` override API, and the JSON and CSV columns. If you rename it, rename all four together.

Every view **leads with the identification and trails the number**, in `.pid` / `.sid` (`.glabel` / `.gsub` in the graph). Where a party has no identification the number takes `.pid` — it is the primary, not a demoted secondary with nothing above it. Same order in `text` and `dot`: `Identification (number)`. Only the tooltips carry it unshortened; everywhere else it is the first few words (`shortIdent`), because free text runs long enough to push the timestamp off a tree row.

An identification may be in **either script whatever the UI language is**, so it is never forced to the page's direction. HTML surfaces wrap it in `<bdi>`; the graph has no such spelling in SVG, so `isRtlText()` reads the direction off the first strong character and `anchorFor()` turns that back into the box's leading edge. Force it wrong and the run's *trailing* punctuation jumps to the front — `Farah Haddad,…` renders as `…,Farah Haddad`.

### Layer summaries (experimental, off by default)

One short sentence per **hop** — "John called 3 taxi drivers and his brother" — written by Claude from the free-text identifications. A *hop* is one expanding party and everyone it reached in one step, **not** a whole layer: a layer holds calls from several different parties, and a sentence about "who X called" is only true of one of them. `HopGroup.outbound` carries the direction, because up-trees read "… called X" and down-trees "X called …".

Split so the engine keeps its rules: `engine/summary.py` is **pure** (`plan_hops` → `HopGroup`s, stdlib only, no model); `llm/` is a service package holding the config and the Anthropic client. The engine never imports `llm/`. Sentences reach the viewer as `BuildResult.summaries` (keyed `"<forest>:<tree>:<layer>:<number>"`), which `as_dict()` emits **only when non-empty**, so every existing consumer of that payload sees the shape it always saw.

**Four independent switches**, outermost first — the feature has to be hideable at every level: no `config/llm.json` (or `"enabled": false`) → off for the deployment; `anthropic` not installed (it is in `requirements-llm.txt`, not `requirements.txt`) → off, with a logged warning; `"summarize": false` on the build request (the default) → off for that build; no sentences in the result → the views render nothing. `GET /api/health` reports `features.summaries` so the UI hides the checkbox rather than offering one that would do nothing.

**A failed summary is never a failed build.** The forest is the product and the sentences are commentary on it, so every error — missing package, unreachable endpoint, refusal — is caught, logged, reported in the job's progress lines, and the trees are returned. Batches ask for structured output keyed by hop id, never prose to be parsed, so a sentence cannot be attributed to the wrong hop.

Config lives in `config/llm.json` rather than `CALLTREES_*` because the model, endpoint, effort and prompt are what you retune while using it. It borrows `providers.json`'s `${ENV_VAR}` interpolation, and `base_url` points at an Anthropic-compatible gateway for the networks that cannot reach `api.anthropic.com`.

**A broken `llm.json` disables the feature; it does not stop the service** — the one place this deliberately parts company with the registry, which *is* fatal on a bad file because nothing works without providers. `LlmConfigLoader.load()` still raises so callers can validate deliberately; `load_llm_config_or_disable()` is what `app.py` uses, and it logs the reason at ERROR. Anything that can only stop an optional feature must only stop that feature.

### Language and direction

English and Hebrew, and **direction is a property of the language, not a second setting** — nothing can select Hebrew and get an LTR page. Three tables, no fourth: `render/html.py:LANGUAGES` (code → dir + default title), `render/assets/viewer.js:STRINGS` (the page's own labels), `frontend/src/i18n.jsx` (the app shell, plus `api/schemas/builds.py:LangName` so the API accepts the code). The frontend's choice travels to the backend as `/result?format=html&lang=`, so switching language re-fetches the page rather than restyling it — one renderer, in every language.

Both stylesheets are written in **logical properties** (`padding-inline-start`, `text-align: start`, `margin-inline-end`), so RTL is `dir="rtl"` on the root and nothing else. Two things logical CSS cannot reach mirror explicitly in `viewer.js`: the graph's SVG (node columns are computed from the right, so a tree still grows outwards from its seed in the reading direction — mirroring the finished SVG with a transform would have flipped the labels too) and the timeline's percentages (`startEdge()` picks `left`/`right`). Phone numbers, call ids and timestamps are never translated and are pinned LTR with `<bdi>` or `dir="ltr"`; the tree row's arrow flips (`T("arrow")`) because in an RTL flex row the caller sits on the right.

`T()` falls back to English for a missing key, so a half-translation would ship silently — `tests/test_render.py:TestViewerStrings` reads the asset as text and fails on any key present in one language and not the other.

### The linking rule (the core invariant)

For an up-tree, child call Q extends parent P when: `Q.receiver == P.caller`, `Q.start <= P.end`, and `P.start - Q.end <= window`. The gap goes **negative when calls overlap**, so concurrent calls link naturally. Down-trees are the mirror image. `tests/test_linking.py` pins the boundary conditions — treat it as the spec.

### One call, one place (the other core invariant)

Within a seed, **a call appears in exactly one tree, exactly once**. Reporting one event as two findings is the worst failure mode this tool has, so three mechanisms in `builder.py` enforce it and none of them drops data:

- **Root grouping** (`_group_into_trees`) — trees are the connected components of what was built. Roots no further apart than the window are one episode (interval-merge on a *running* end, so a long call still holds the group together); roots whose branches meet fuse too.
- **One node per call** — the builder keeps a per-forest registry keyed by `call_id`. A parent reaching an already-known call appends to its own `also_links_to` instead of growing a duplicate subtree. Expansion never walks *up* to find other parents — that would not terminate.
- **Repeat marking** (`_mark_repeats`) — calls between the same ordered pair inside one tree get `repeat_index` / `repeat_count`, so "again" is said rather than shown.

Consequences to keep in mind when editing: the old per-branch number cycle guard is gone (one-node-per-call subsumes it, and it suppressed the very repeats that now merge); `minimal_tree_layers` / `minimal_tree_width` measure the merged tree; the graph view needs no special handling because its edges are calls, not parent-child links. Seeds stay independent — dedup is per forest.

### Why breadth-first + exact cache

Depth-first against a rate-limited service is pathological (requests scale with tree size, are sequential, and re-fetch shared numbers per branch). The builder expands one whole layer per batched request, so requests scale with `max_layers`, not result size. `search_bounds()` computes the widest time range any call could occupy *before* the first request, so every fetch uses identical bounds — the cache is exact (a number is fetched or not) and needs no interval arithmetic. `AdaptiveLimiter` uses AIMD (TCP-style: creep up, halve on 429, jittered backoff) to find an undocumented rate ceiling empirically.

## The viewer — one copy

`src/calltrees/render/assets/viewer.js` is the single source of HTML rendering: `render/html.py` inlines it into the self-contained page, and the React frontend embeds that page in an iframe rather than keeping its own renderer. Don't introduce a second copy anywhere.

## Conventions

- ruff line-length 96 (E501 ignored); rule set `E,F,W,I,N,UP,B,C4,SIM,RET`. mypy strict.
- Parameter names in the domain are spelled out (`time_difference_between_calls`, `phone_numbers_expansion`, `is_tree_up`) — match the existing spelling everywhere: API, config, UI.
- `max_layers` counts expansion **steps**, not tiers: `--max-layers 4` yields five tiers.
- Timestamps without a zone are read as UTC. National and international number forms are **not** reconciled (`05551234` ≠ `+97255551234`); convert to E.164 before loading if data mixes them.
- The test fixture is a planted cascade plus four decoys, **each rejected for a different reason** — keep that property when editing fixtures, or filter bugs become indistinguishable from linking bugs.
