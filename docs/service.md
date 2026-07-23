# calltrees service

The FastAPI layer of `calltrees`, plus a registry of
the CDR services you query. It is orchestration over the analytical core —
the core never imports from it.

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp config/services.example.json config/services.json   # then edit

python src/main.py         # environment variables below override the defaults
```

Interactive API docs at `http://localhost:8000/docs`. (`main.py` wraps
`uvicorn calltrees.app:app`, which works too.)

If a built frontend exists (`cd frontend && npm run build`, or set
`CALLTREES_FRONTEND` to its `dist/`), the same process serves the UI at `/` —
one port, one origin, no CORS, and an API key never blocks the UI itself.

Tests:

```bash
pytest tests/test_api.py -q
```

## The service registry

This is how you connect to your own systems. Each entry pairs **how to reach a
service** (`source`) with **how that service names its fields** (`fields`) —
which is the whole point, because your services return the same kind of rows
under different key names.

```json
{
  "services": {
    "acme-cdr": {
      "description": "Primary switch CDR export",
      "source": {
        "type": "http",
        "url": "https://acme.internal/api/calls",
        "headers": { "Authorization": "Bearer ${ACME_TOKEN}" },
        "chunk_size": 50,
        "numbers_key": "msisdns",
        "records_key": "rows"
      },
      "fields": {
        "call_id": "id",
        "caller": "a_number",
        "receiver": "b_number",
        "start": "start_ts",
        "end": "end_ts"
      }
    }
  }
}
```

- `${ENV_VAR}` in any string is substituted from the environment at startup, so
  the file can be committed or mounted while tokens stay out of it. A missing
  variable is a startup error, not a silent empty header.
- `source` accepts every field of the library's `SourceConfig`: payload key
  names (`numbers_key`, `role_key`, `role_values`, `since_key`, `until_key`,
  `records_key`), pacing (`start_rate`, `max_rate`), `chunk_size`,
  `max_workers`, `max_retries`, `timeout`.
- `time_format` says how the time bounds are rendered in the request:
  `"epoch"` (seconds, default), `"epoch_ms"`, or `"iso"` (ISO 8601 UTC).
  `records_path` is a dotted path to the records array when the response
  nests it (`"hits.records"`).
- Adding or re-pointing a service is a config change plus a restart. No rebuild.
- If your service differs by more than body shape (signed requests, pagination),
  write a `fetch_batch` (contract documented on `RemoteCallSource` in
  `src/calltrees/engine/sources/remote.py`) rather than bending the registry.

The registry may be empty or absent — the API still accepts inline sources and
uploaded records, which is how you try it before wiring anything real.

### A nested request body

When a service's body is more than a flat object, give a `body_template`: the
exact JSON it expects, with `{{numbers}}`, `{{since}}`, `{{until}}`, and
`{{role}}` dropped wherever those values belong. It nests to any depth, and a
value that is *exactly* a placeholder becomes the real typed value — so
`"{{numbers}}"` is sent as a JSON array, not as text.

```json
"source": {
  "type": "http",
  "url": "https://REPLACE-ME/query",
  "headers": { "Authorization": "Bearer ${API_TOKEN}" },
  "chunk_size": 100,
  "body_template": {
    "field": "{{numbers}}",
    "role": "{{role}}",
    "time_field": { "match": { "start_time": "{{since}}", "end_time": "{{until}}" } }
  },
  "time_format": "iso",
  "records_path": "hits.records"
}
```

`body_template` replaces the flat `*_key` body when set; `role_values` still
decides what `{{role}}` resolves to (first value up-tree, second down-tree).
`${ENV_VAR}` interpolation runs over the template too, so a token can sit
inside it.

## When a provider refuses a query

A 4xx from a provider fails the job with the provider's own explanation — the
response body is kept in the error (`400 from https://... -- service says:
{...}`) and shown in the UI, not just the status line. On the server side the
log records the exact request body and response body together:

```
12:04:11 ERROR   calltrees.remote: 400 Bad Request from https://billing.internal/query
  request body:  {"field": ["+1555..."], "time_field": {"match": {...}}}
  response body: {"error": "time_field.match.start_time: expected ISO 8601, got epoch"}
```

Run with `CALLTREES_LOG_LEVEL=debug python src/main.py`
to also log every *successful* outgoing request body — the fastest way to
compare what is actually sent against what the provider's API expects. Job
lifecycle (started / done / failed, with tracebacks for crashes) is logged
under `calltrees.jobs`; the API's own 4xx responses under `calltrees.api`.

## Rate limits: tuning a provider

Requests per build scale as `layers x ceil(new_numbers / chunk_size)` — the
builder expands breadth-first and every number is fetched at most once per
build — so the knobs, in order of impact:

- **`chunk_size`** — set it to the largest batch the provider accepts. Halving
  request count beats any pacing tweak.
- **`start_rate` / `max_rate`** (requests per second) — if the provider's
  limit is *documented*, set `max_rate` just under it and `start_rate` close
  to that: you get full speed with zero 429s. If it is *undocumented*, leave
  headroom and let the AIMD limiter find the ceiling: it creeps up while
  requests succeed and halves on every 429, with jittered backoff and
  `Retry-After` honoured.
- **`max_workers`** — parallel requests per build. Raise it only alongside
  the rates; the limiter paces all workers globally, so extra workers beyond
  the rate just wait.

Pacing is shared **per provider across concurrent builds**: every job hitting
the same preset draws from one limiter, so parallel builds cannot collectively
exceed the provider's ceiling. Watch `source_stats` on a finished job
(`requests`, `cache_hits`, `numbers_fetched`) to verify a provider is being
queried as batched as you expect.

## Configuration

All environment variables, prefix `CALLTREES_`:

| Variable | Default | Meaning |
|---|---|---|
| `CALLTREES_HOST` | `127.0.0.1` | Bind address (`0.0.0.0` in docker) |
| `CALLTREES_PORT` | `8000` | Bind port |
| `CALLTREES_REGISTRY` | `config/services.json` | Path to the registry |
| `CALLTREES_LOG_LEVEL` | `info` | `debug` logs every outgoing provider request body |
| `CALLTREES_API_KEY` | unset | When set, every `/api` call needs `X-API-Key` (except `/api/health`) |
| `CALLTREES_CORS_ORIGINS` | `*` | Comma-separated allowed origins |
| `CALLTREES_MAX_WORKERS` | `4` | Concurrent builds |
| `CALLTREES_JOB_TTL_SECONDS` | `3600` | How long finished jobs are kept |
| `CALLTREES_MAX_JOBS` | `200` | Cap on remembered jobs |

## API

A build runs in the background: `POST` returns a job, you poll it, then fetch
the rendered result. Configuration problems (unknown service, bad parameters)
come back from the `POST` itself as a 4xx, not as a job that fails later.

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Liveness; never requires the API key |
| `GET /api/services` | Configured services and their field mappings (no secrets) |
| `POST /api/builds` | Start a build → `202 {id, status}` |
| `GET /api/builds/{id}` | Status, progress lines, metrics, fetch stats |
| `GET /api/builds/{id}/result?format=` | `tree`, `unicode`, `json`, `csv`, `dot`, `html` |
| `GET /api/builds/{id}/stream` | SSE progress |
| `DELETE /api/builds/{id}` | Forget a job |

A build names its data in exactly one of three ways:

```jsonc
// a configured service (the normal path)
{ "service": "acme-cdr", "params": { ... } }

// an ad-hoc target
{ "source": { "type": "http", "url": "...", "records_key": "rows" }, "params": { ... } }

// rows supplied inline, for exploring a dataset
{ "records": [ { "call_id": "c1", ... } ], "params": { ... } }
```

`params` mirrors the library's `TreeParams` exactly — `start_time`, `end_time`,
`time_difference_between_calls`, `phone_numbers_expansion`, `is_tree_up`,
`max_layers`, `minimal_call_length`, `fan_out_limit`. An optional `fields`
object overrides the service's mapping for one request.

`start_time`/`end_time` bound the search: a root is any call overlapping that
range, so a wide range can return several unrelated trees per seed rather than
one. `time_difference_between_calls` is unrelated to the range — it is the
max gap allowed between consecutive calls in a chain, reapplied at every hop.

Example:

```bash
curl -X POST localhost:8000/api/builds -H 'Content-Type: application/json' -d '{
  "service": "acme-cdr",
  "params": {
    "start_time": "2026-07-20T11:55:00Z",
    "end_time": "2026-07-20T12:05:00Z",
    "time_difference_between_calls": 300,
    "phone_numbers_expansion": ["+15550100001"],
    "is_tree_up": true,
    "max_layers": 4,
    "minimal_call_length": 30
  }
}'
```

## Layout

One package per responsibility; `app.py` is the composition root where they
are wired together, and the only place objects are constructed.

```
src/main.py           the entry point
src/calltrees/
    app.py            composition root: settings -> registry -> jobs -> BuildService -> routers
    settings.py       environment -> Settings
    log.py            logging setup
    exceptions.py     service errors (JobNotFoundError, ResultNotReadyError)
    api/              everything FastAPI
        schemas/        request/response models (names match the engine's)
        routes/         thin controllers: health, services, builds
        dependencies.py Depends() providers -- routes never touch app.state
        errors.py       exception -> HTTP status, in one place
        security.py     optional X-API-Key middleware
        streams.py      SSE progress stream
    registry/         the named CDR services
        presets.py      ServicePreset -- one configured service
        registry.py     ServiceRegistry -- lookup
        loader.py       RegistryLoader -- services.json + ${ENV_VAR} -> registry
    jobs/             background execution, knows nothing about builds
        models.py       Job + JobStatus -- the entity, owns its state transitions
        store.py        JobStore -- remembers jobs, bounds memory (TTL + cap)
        executor.py     JobExecutor -- thread pool, queued -> running -> done/error
    builds/           what a build is
        strategies.py   one class per data source: preset / ad-hoc / inline records
        resolver.py     BuildResolver -- picks the strategy a request calls for
        renderer.py     ResultRenderer -- BuildResult + format -> body + content type
        service.py      BuildService -- the facade the routes call
    engine/           the analysis itself (stdlib only; imports nothing above)
    render/           output formats + the inlined viewer assets
```

To support a new way of supplying calls, add a `SourceStrategy` in
`builds/strategies.py` and register it in `BuildResolver.default()`; routes,
jobs and rendering are untouched.

## Known limits

- **The job store is in-memory and single-process.** Run one worker
  (`uvicorn` without `--workers`), or jobs created on one process will be
  invisible to another. A shared store (Redis) is the fix if you outgrow that.
- **Results live in memory** until they expire (`CALLTREES_JOB_TTL_SECONDS`)
  or the cap (`CALLTREES_MAX_JOBS`) evicts them. Large forests held for a long
  TTL cost memory.
- **No cancellation.** `DELETE` forgets a job; a build already running finishes
  in the background.
