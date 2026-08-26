# calltrees service

The FastAPI layer of `calltrees`, plus a registry of
the CDR providers you query. It is orchestration over the analytical core —
the core never imports from it.

## Run it

Everything here lives in `backend/`, which is a deployable of its own — the UI
in `frontend/` is a separate image that talks to this one over HTTP.

```bash
cd backend
python3 -m venv ../.venv && source ../.venv/bin/activate
pip install -r requirements.txt

cp config/providers.example.json config/providers.json   # then edit

python src/main.py         # environment variables below override the defaults
```

Interactive API docs at `http://localhost:8000/docs`. (`main.py` wraps
`uvicorn calltrees.app:app`, which works too.)

`CALLTREES_FRONTEND` still points at a built `dist/` if you want one process
serving both — handy on a laptop, and it is what makes an API key never block
the UI. In a cluster the two are separate Deployments and this is left unset;
see [`deploy/openshift`](../deploy/openshift).

Tests:

```bash
PYTHONPATH=src pytest tests/test_api.py -q
```

## The provider catalog

This is how you connect to your own systems. Each entry pairs **how to reach a
provider** (`source`) with **how that provider names its fields** (`fields`) —
which is the whole point, because your providers return the same kind of rows
under different key names.

```json
{
  "providers": {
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
- Adding or re-pointing a provider is a config change plus a restart. No rebuild.
- If your provider differs by more than body shape (signed requests, pagination),
  write a `fetch_batch` (contract documented on `RemoteCallSource` in
  `backend/src/calltrees/engine/sources/remote.py`) rather than bending the catalog.

The catalog may be empty or absent — the API still accepts inline sources and
uploaded records, which is how you try it before wiring anything real.

### A nested request body

When a provider's body is more than a flat object, give a `body_template`: the
exact JSON it expects, with placeholders dropped wherever the values belong. It
nests to any depth, and a value that is *exactly* a placeholder becomes the real
typed value — so `"{{numbers}}"` is sent as a JSON array, not as text.

| Placeholder | Value | Type |
|---|---|---|
| `{{numbers}}` | the batch of numbers to look up | array |
| `{{role}}` | which side those numbers are on (`role_values`, default `receiver`/`caller`) | string |
| `{{since}}` / `{{until}}` | the time bounds, rendered per `time_format` | number or string |
| `{{exclude}}` | numbers to filter out (from the build's `phone_numbers_exclude`) | array |
| `{{min_call_length}}` | drop calls shorter than this, seconds (the build's `minimal_call_length`) | number |
| `{{max_call_length}}` | drop calls longer than this, seconds (the build's `maximal_call_length`; `0` = no ceiling) | number |
| `{{circle}}` | when set, only calls whose other party is in this array matter (the build's `phone_numbers_circle`) | array |

```json
"source": {
  "type": "http",
  "url": "https://REPLACE-ME/query",
  "headers": { "Authorization": "Bearer ${API_TOKEN}" },
  "chunk_size": 100,
  "body_template": {
    "start_time": "{{since}}",
    "end_time": "{{until}}",
    "a_phone": "{{numbers}}",
    "a_role": "{{role}}",
    "b_phone_number_not": "{{exclude}}",
    "min_len_call": "{{min_call_length}}"
  },
  "time_format": "iso",
  "records_path": "hits.records"
}
```

`body_template` replaces the flat `*_key` body when set; `role_values` still
decides what `{{role}}` resolves to (first value up-tree, second down-tree).
`${ENV_VAR}` interpolation runs over the template too, so a token can sit
inside it. `{{exclude}}`, `{{circle}}` and the two length bounds are hints for
server-side filtering — the builder enforces all of them regardless, so a
provider that ignores them still returns correct trees.

### One provider, partitioned by prefix

Sometimes one database is reached through several endpoints, each serving a
fixed set of phone prefixes — you must query endpoint A for `+1…` numbers and
endpoint B for the rest. Give the provider `routes` instead of a `source`: it
shares one `fields` mapping, and each route names its `prefixes` and its
`source`.

```json
"billing": {
  "description": "One billing DB, two endpoints partitioned by prefix",
  "fields": { "call_id": "cdr_ref", "caller": "calling_party", "...": "..." },
  "routes": [
    { "prefixes": ["+1"],          "source": { "type": "http", "url": "https://billing-na.internal/cdr" } },
    { "prefixes": ["+972", "+44"], "source": { "type": "http", "url": "https://billing-intl.internal/cdr" } }
  ]
}
```

A build names it like any other provider (`{"provider": "billing", …}`). This
is **not** the same as running two builds: a call tree crosses prefixes as it
expands (a `+1` number calls a `+972` number), and which numbers appear is only
known layer by layer — so each number is routed to its endpoint *during* the
build, and the results merge into one tree. Every endpoint keeps its own cache
and its own rate limiter.

- Prefixes are matched against the normalised number (`+` and digits), **longest
  match wins**, so `+1555` can override a broader `+1`.
- A prefix may appear in only one route (disjoint partitions).
- A number matching no prefix is **reported and skipped**, not fatal. There is
  no endpoint that could answer for it, so nothing is queried and it is not
  expanded any further; the call that reached it stays in the tree, and the
  build's progress names it once:

  ```
  no prefix route for 1 number(s): +445550100001 -- not queried, so they are
  not expanded further
  ```

  A foreign number two hops out is a normal thing for a real cascade to do, and
  throwing away everything already found over it helps nobody. To send those
  somewhere instead, mark a route `"default": true` (no `prefixes` needed).
- A routed provider has no single `source`; use `routes`, not both.

## Logs

`CALLTREES_LOG_FORMAT` picks the shape:

- **`text`** (default) — one readable line per event, for a terminal.
- **`json`** — one JSON object per line, for **Filebeat → Elasticsearch**. Every
  field is already structured, so no Grok parsing: point Filebeat at the
  container's stdout with `json.keys_under_root: true` and filter on the fields
  directly. The docker image sets `CALLTREES_LOG_FORMAT=json` by default.

**Correlation ids.** Every build carries a `request_id` (the HTTP call) and a
`job_id` (the background job), stamped onto *every* record it produces —
including provider calls deep in the engine's worker threads. So investigating
a failure is one filter, then one pivot: find the error, read its `job_id`,
filter that `job_id` for the request, the queue, each provider call, and the
failure — the whole story on one id.

Loggers by layer: `calltrees.request` (one line per HTTP request, with method,
path, status, `duration_ms`), `calltrees.builds` (a build queued, joining
`request_id` → `job_id`), `calltrees.jobs` (job started / done / failed, with
`duration_ms` and counts; tracebacks on a crash), `calltrees.remote` (every
provider call and error).

**When a provider refuses a query**, the `provider.error` record carries the
status, the request body, and the provider's own response body — the "why":

```json
{"@timestamp": "2026-07-23T08:59:48+00:00", "level": "ERROR",
 "logger": "calltrees.remote", "job_id": "fbe2b28719524c9c",
 "event": "provider.error", "http_status": 400,
 "provider_url": "https://billing.internal/query",
 "request_body": "{\"numbers\": [...], \"start_after\": 1784504700.0}",
 "response_body": "{\"error\": \"start_time: expected ISO 8601, got epoch\"}"}
```

That same explanation is put on the job's error and shown in the UI, not just
the status line. Set `CALLTREES_LOG_LEVEL=debug` to also log every *successful*
outgoing request body (`provider.request`) — the fastest way to compare what is
actually sent against what the provider's API expects.

Common queries once it is in Elastic: `event:job.failed` (every failed build),
`event:provider.error` (providers rejecting requests), `job_id:"<id>"` (one
build end to end), `http_status:>=500` (server faults).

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
the same provider draws from one limiter, so parallel builds cannot collectively
exceed the provider's ceiling. Watch `source_stats` on a finished job
(`requests`, `cache_hits`, `numbers_fetched`) to verify a provider is being
queried as batched as you expect.

## Configuration

All environment variables, prefix `CALLTREES_`:

| Variable | Default | Meaning |
|---|---|---|
| `CALLTREES_HOST` | `127.0.0.1` | Bind address (`0.0.0.0` in docker) |
| `CALLTREES_PORT` | `8000` | Bind port |
| `CALLTREES_REGISTRY` | `config/providers.json` | Path to the provider catalog |
| `CALLTREES_LLM_CONFIG` | `config/llm.json` | Layer summaries. Missing file = feature off |
| `CALLTREES_SCORING_CONFIG` | `config/scoring.json` | Tree scores. Missing file = feature off |
| `CALLTREES_IDENTITY_CONFIG` | `config/identity.json` | Identity cards. Missing file = feature off |
| `CALLTREES_TRANSCRIPTS_CONFIG` | `config/transcripts.json` | Speech to text. Missing file = feature off |
| `CALLTREES_LOG_LEVEL` | `info` | `debug` logs every outgoing provider request body |
| `CALLTREES_LOG_FORMAT` | `text` | `json` for one object per line (Filebeat → Elastic) |
| `CALLTREES_API_KEY` | unset | When set, every `/api` call needs `X-API-Key` (except `/api/health`) |
| `CALLTREES_CORS_ORIGINS` | `*` | Comma-separated allowed origins. The UI's own origin, when the browser calls this service directly |
| `CALLTREES_FRONTEND` | `../frontend/dist` | A built UI to serve at `/`, for one process serving both. Ignored when the directory is absent, which is the normal case |
| `CALLTREES_MAX_WORKERS` | `4` | Concurrent builds |
| `CALLTREES_JOB_TTL_SECONDS` | `3600` | How long finished jobs are kept |
| `CALLTREES_MAX_JOBS` | `200` | Cap on remembered jobs |

### In a cluster (OpenShift, Kubernetes)

The manifests are in [`deploy/openshift`](../deploy/openshift): two
Deployments, two Services, two Routes, and a `deploy.sh` that wires them to
each other. That README is the deployment guide; this section is the *why*
behind the two settings that decide whether the pod is reachable at all, both
of which fail in ways that read like something else.

**Bind to every interface.** `CALLTREES_HOST` is an interface of *this
container*, never the name of the Service or Route in front of it. The default
`127.0.0.1` is correct on a laptop and wrong in a pod, where nothing outside
the pod can reach a loopback socket — so the Route answers with connection
errors while the container looks perfectly healthy. Set `CALLTREES_HOST=0.0.0.0`
(the image already does). Startup logs a warning if it finds itself bound to
loopback inside a cluster.

Putting the Service or Route hostname there instead fails the other way: the
name does not resolve *inside* the pod, and uvicorn's own error for that names
nothing you set —

```
socket.gaierror: [Errno -2] Name or service not known
socket.gaierror: [Errno 8] nodename nor servname provided, or not known
```

(the errno depends on the libc — glibc gives -2, BSD and macOS 8). `main.py`
resolves the address before uvicorn does and refuses with a sentence naming
`CALLTREES_HOST` instead. Starting through `uvicorn calltrees.app:app` directly
skips that check.

**The same error from a build, not from startup**, means a *provider* hostname
does not resolve from inside the cluster — very often a name that is correct on
the network `providers.json` was written on and unknown to the cluster's DNS.
Those messages name the host and the URL. Ask for the fully qualified name, or
add the search domain the pod is missing.

**Mount the config.** The image carries no `config/` directory:
`CALLTREES_REGISTRY` must point at a mounted ConfigMap or Secret
(`/app/config/providers.json` by default). A missing or malformed
`providers.json` is fatal at startup and says so — deliberately, since there is
no service without providers. The four optional feature configs are the
opposite: missing means the feature is simply off.

**Arbitrary UID.** OpenShift runs the container as a random UID in the `root`
group, so nothing may depend on a named user existing or on writing inside the
image. Nothing does: the image hands `/app` to group 0, the service writes no
files, and its manifest therefore asks for a read-only root filesystem.

**The UI is a separate Deployment**, and it learns where this service is at
*run time* — `CALLTREES_API_BASE`, written into the page when its container
starts, so one image works in any namespace. With the browser calling this
service directly from the UI's own origin, that origin has to appear in
`CALLTREES_CORS_ORIGINS`; with nginx proxying `/api` instead (`BACKEND_URL` on
the UI), it is one origin and CORS never comes up. Both work with the same two
images — see the deploy README.

## API

A build runs in the background: `POST` returns a job, you poll it, then fetch
the rendered result. Configuration problems (unknown service, bad parameters)
come back from the `POST` itself as a 4xx, not as a job that fails later.

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Liveness; never requires the API key. `features` reports optional capabilities (`summaries`, `scores`, `identities`, `transcripts`) so a client can hide a control it cannot use |
| `GET /api/providers` | Configured providers and their field mappings (no secrets) |
| `POST /api/builds` | Start a build → `202 {id, status}`. The four commentary flags — `summarize`, `score`, `identify`, `transcribe` — are ignored when the server has no service for them, and none of them can fail a build |
| `GET /api/builds/{id}` | Status, progress lines, metrics, fetch stats, `partial_seq`, `phases` |
| `GET /api/builds/{id}/result?format=` | `tree`, `unicode`, `json`, `csv`, `dot`, `html`; `&lang=en\|he` translates the `html` page and sets its direction; `&live=true` renders the forest as it stands rather than 409-ing while the build runs (`html` and `json` only) |
| `GET /api/builds/{id}/transcript/{call_id}` | What was said on one call, fetched now if the build's capped sweep did not cover it |
| `GET /api/builds/{id}/stream` | SSE progress |
| `DELETE /api/builds/{id}` | Forget a job |

A build names its data in exactly one of four ways:

```jsonc
// a configured service (the normal path)
{ "provider": "acme-cdr", "params": { ... } }

// an ad-hoc target
{ "source": { "type": "http", "url": "...", "records_key": "rows" }, "params": { ... } }

// rows supplied inline, for exploring a dataset
{ "records": [ { "call_id": "c1", ... } ], "params": { ... } }

// the calls an earlier build already fetched -- no provider traffic at all
{ "from_build": "9f2c1ab34de5f678", "params": { ... } }
```

Alongside the four commentary flags, a build may carry **`package_id`** — the
case, batch or dataset a scoring service should answer about. It is
substituted wherever `config/scoring.json` writes `{{package_id}}` (url,
header, or body template), percent-encoded in the url only, and reaches no
other service. A scoring config that uses the placeholder will not be asked at
all without it, and says so in the build's progress.

`from_build` is the short loop: a wider window, a shape filter, the other
direction or a commentary you did not ask for the first time, run over the
calls you already have. Only the calls that build **kept** are there, so
widening the range or raising `max_layers` finds *less*, not more — a genuinely
new question is still a new build. The job must be finished; an unknown or
unfinished id is a `400` on the `POST`, because the id is an input to this
request.

### Which part is still running

`status` is one word for up to five separate waits: the forest is built, then
the scores, the cards, the transcripts and the summaries are fetched onto it,
each a round trip to a different service. The forest lands first, so a client
showing it looks finished while three services are still being asked.

`phases` on the job view says which is which, in the order they run and
including only the parts this request asked for:

```jsonc
"phases": {
  "trees":       { "state": "done",    "note": "36 call(s) in 4 tree(s)" },
  "scores":      { "state": "done",    "note": "4 of 4 tree(s)" },
  "transcripts": { "state": "running", "note": "" },
  "summaries":   { "state": "pending", "note": "" }
}
```

Five states: `pending`, `running`, `done`, `skipped`, `failed`. **`skipped` and
`failed` are not the same thing** — skipped means nobody asked, there was
nothing to ask about, or this deployment has no such service, and the forest is
complete as it stands; failed means the question *was* asked and went
unanswered, so what is missing might have been there. A commentary still never
fails a build: a failed phase is reported and the trees are returned.

### Watching a build

A build publishes its forest after every expansion step. `partial_seq` on the
job view counts them, and `?live=true` renders the latest — as HTML, or as JSON
for a client that already has the page on screen and only wants the data. The
payload carries `"partial": true` and every view says so, because an unfinished
forest must never be read as a finished one. A finished job ignores the flag
and serves its real result, so `live` only ever adds an answer where there
would have been a `409`.

`params` mirrors the library's `TreeParams` exactly — `start_time`, `end_time`,
`time_difference_between_calls`, `phone_numbers_expansion`,
`phone_numbers_exclude`, `is_tree_up`, `max_layers`, `minimal_call_length`,
`maximal_call_length`, `fan_out_limit`, `minimal_tree_layers`,
`minimal_tree_width`. An optional `fields` object overrides the provider's
mapping for one request.

Any field may name **one key or a list of keys**, tried in order until one the
row actually carries is found:

```json
"fields": {
  "caller":   ["calling_party", "a_number"],
  "receiver": ["called_party", "b_number"]
}
```

which is how one mapping covers a provider whose rows are not uniform — an
endpoint that renamed a column, a feed that merged two historical formats —
without a second registry entry per shape. A key that is **present but null
counts as absent**, so a provider that returns every column and nulls the ones
it has no value for still falls through to the next name. A row carrying none
of the candidates is rejected and reported, naming every key that was tried.

`minimal_tree_layers` and `minimal_tree_width` discard whole trees once the
forest is built, keeping only those at least that many expansion steps deep and
that many calls across their widest tier. Both default to `0`, which keeps
everything. They narrow the response, not the search — the number of provider
requests is identical either way. How many trees they removed is reported as
`trees_filtered` on the job summary and in every rendered format. Setting
`minimal_tree_layers` above `max_layers` is a `400`: no tree could ever reach
it, and an empty forest would read as "nothing found".

`start_time`/`end_time` bound the search: a root is any call overlapping that
range, so a wide range finds several roots per seed. Those become several trees
only where they are genuinely separate — roots within
`time_difference_between_calls` of one another are one episode and share a
tree, as do roots whose branches meet. Within a seed a call appears in exactly
one tree, exactly once; `roots_merged` and `cross_links` on the job summary say
how often that mattered. `time_difference_between_calls` is otherwise unrelated
to the range — it is the max gap allowed between consecutive calls in a chain,
reapplied at every hop.

Example:

```bash
curl -X POST localhost:8000/api/builds -H 'Content-Type: application/json' -d '{
  "provider": "acme-cdr",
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
backend/src/main.py   the entry point
backend/src/calltrees/
    app.py            composition root: settings -> registry -> jobs -> BuildService -> routers
    settings.py       environment -> Settings
    log.py            structured logging (text/json) + contextvar correlation ids
    exceptions.py     service errors (JobNotFoundError, ResultNotReadyError)
    configfile.py     one reader for the four optional-feature config files
    httpjson.py       one JSON POST, and the care around its failure
    api/              everything FastAPI
        schemas/        request/response models (names match the engine's)
        routes/         thin controllers: health, providers, builds
        dependencies.py Depends() providers -- routes never touch app.state
        errors.py       exception -> HTTP status, logged in one place
        security.py     optional X-API-Key middleware
        middleware.py   per-request logging + request_id
        streams.py      SSE progress stream
    registry/         the named CDR providers
        provider.py     CdrProvider -- one configured provider
        catalog.py      ProviderCatalog -- lookup over the providers
        loader.py       CatalogLoader -- providers.json + ${ENV_VAR} -> catalog
    jobs/             background execution, knows nothing about builds
        job.py          Job + JobStatus -- the entity, owns its state transitions
        store.py        JobStore -- remembers jobs, bounds memory (TTL + cap)
        executor.py     JobExecutor -- thread pool, queued -> running -> done/error
    builds/           what a build is
        strategies.py   one class per data source: preset / ad-hoc / inline / earlier build
        resolver.py     BuildResolver -- picks the strategy a request calls for
        renderer.py     ResultRenderer -- BuildResult + format -> body + content type
        build_service.py  BuildService -- the facade the routes call
    llm/              layer summaries (optional; the only one with an SDK)
    scoring/          tree scores (optional)
    identity/         identity cards (optional)
    transcripts/      speech to text (optional)
    engine/           the analysis itself (stdlib only; imports nothing above)
    render/           output formats + the inlined viewer assets
```

The four optional packages are the same shape on purpose: a config dataclass
and loader, an HTTP client, and a pure half in `engine/` that plans what to ask
and folds what comes back. The engine never imports any of them.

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
