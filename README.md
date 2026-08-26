# calltrees

Build **call trees** from call detail records (CDRs): chains of calls linked in
time that either converge on a number — who fed into it — or diverge from one —
how something spread outward.

- **Two deployables, one repository.** `backend/` is the service and the engine,
  `frontend/` is the UI, and they meet over HTTP — one Deployment each, with the
  OpenShift manifests in `deploy/openshift/`.
- **Connect your own providers by config.** Point it at your CDR providers in a
  JSON file — each with its own field names and request shape — no code changes.
- **Built for rate-limited providers.** Batched, cached, adaptively paced — and
  a closed **circle** search prefetches every possible number in one batch.
- **Offline by design.** The HTML output inlines everything; nothing fetches a CDN.
- **Measurable.** Every build reports its runtime and provider query counts, and
  `backend/tools/bench.py` runs whole suites of cases and diffs two versions.

```
--- tree 1: 8 call(s), 2 root call(s), 4 tier(s), width 3
+15550100003 → +15550100001  [11:59:00-12:00:30, 90s]  #c002
└── +15550100006 → +15550100003  [11:52:00-11:55:00, 180s]  #c005
+15550100002 → +15550100001  [12:00:00-12:02:00, 120s]  #c001
├── +15550100004 → +15550100002  [11:50:00-11:56:00, 360s]  #c003
│   └── +15550100007 → +15550100004  [11:40:00-11:47:00, 420s]  #c006
│       └── +15550100009 → +15550100007  [11:30:00-11:38:00, 480s]  #c008
└── +15550100005 → +15550100002  [11:58:00-11:59:30, 90s]  #c004
    └── +15550100008 → +15550100005  [11:51:00-11:54:00, 180s]  #c007
```

Two calls reached the sink 30 seconds apart, so that is **one** tree with two
root calls rather than two trees telling you about the same event twice.

## Install

The two halves install separately, because they deploy separately.

```bash
# the service
cd backend
python3 -m venv ../.venv && source ../.venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
cp config/providers.example.json config/providers.json   # point it at your providers

# the UI
cd ../frontend && npm install
```

## Running

```bash
cd backend  && python src/main.py    # API on :8000, API docs at /docs
cd frontend && npm run dev           # UI on :5173, proxying /api to :8000
```

Everything configurable on the backend is an environment variable (all
optional): `CALLTREES_HOST`, `CALLTREES_PORT`, `CALLTREES_REGISTRY`,
`CALLTREES_LOG_LEVEL` (`debug` logs every outgoing provider request body),
`CALLTREES_LOG_FORMAT` (`json` for Filebeat → Elastic) — full list in
`docs/service.md`. The UI needs one thing, and only when the API is not on the
same origin: `CALLTREES_API_BASE`, read at container start-up rather than baked
into the bundle, so one image works against any backend.

**Everything in one go, docker:**

```bash
docker compose up --build      # UI on :8080, API proxied under /api
```

**On OpenShift**, as two Deployments:

```bash
docker build -t <registry>/calltrees-backend:1.0.0  ./backend
docker build -t <registry>/calltrees-frontend:1.0.0 ./frontend
./deploy/openshift/deploy.sh <registry>/calltrees 1.0.0
```

New to OpenShift? [`deploy/openshift/README.md`](deploy/openshift/README.md)
opens with a click-by-click walkthrough in the **web UI** that assumes no
Kubernetes background — no command line at all — and the `oc` version above is
the second half of the same page.

**The tests:**

```bash
cd backend && PYTHONPATH=src pytest tests -q     # engine + API in one suite
```

**Mocks**, to try it before wiring anything real: `backend/mocks/` holds a stand-in for
each outside service — `sample-records.json` for a CDR provider, `scores.json`
for the scoring service's answer, `identities.json` for the identity
directory's and `transcripts.json` for the speech service's (see
`backend/mocks/README.md`). Each is a mock of a *contract*, and all three answer files
are wired by pointing the feature's `url` at an absolute `file:` URL — `urllib`
reads it and ignores the body it would have POSTed, so the client, the fold and
the views run exactly as they do over HTTP.

The CDR sample is 10 numbers (each with an identification) across scenario
bands, one per calendar day, so different cases never bleed into each
other. Point a registry entry of type `file` at it (the `local-sample` entry in
`backend/config/providers.example.json` shows the shape) and build from the UI with
seed `+15550000001`, range `2026-07-20T11:00:00Z`–`13:00:00Z`, window `600`,
min call length `30`. Other days hold a fan-out hub (`07-21`), a 6-hop chain
(`07-22`), cycles (`07-23`), a down-tree (`07-24`), overlapping calls
(`07-25`), an exact boundary gap (`07-26`), several separate trees on one
seed (`07-27`), parse rejects (`07-28`) and repeated calls in a row (`07-29`).

A larger randomized set is also generatable:

```bash
python -c "import json, sys; sys.path.insert(0, 'src'); \
  from calltrees.engine.sampledata import build_sample; \
  json.dump(build_sample(), open('records.json', 'w'))"
```

## Connecting your providers

This is the point of the tool: run it on an internal network and query your own
CDR providers, each with its own field names and request shape.

**Providers are configuration, not code.** Each entry in `backend/config/providers.json`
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

Any field may name **one key or a list of keys** tried in order —
`"caller": ["calling_party", "a_number"]` — which covers a provider whose rows
are not uniform without a second registry entry per shape. A key present but
null counts as absent, so a feed that returns every column and nulls the empty
ones still falls through to the next name.

`fields` may also map the optional `caller_name` / `receiver_name`, which carry
each party's **identification**: free text your provider may put anything in —
a person, a role, an employer, an area, or several of those in one string. (The
keys keep the older `_name` spelling because they are the wire contract; the
views call it identification, because "name" promises one thing and the field
holds many.) It shows up in every output — text, CSV, DOT, the HTML views and
tooltips — and every view leads with it, falling back to the bare number when
there is none. Linking always uses the numbers.

If a provider expects a **nested** request body rather than a flat object, give
it a `body_template` — the exact JSON it wants, with `{{numbers}}`, `{{since}}`,
`{{until}}`, `{{role}}`, `{{exclude}}`, `{{circle}}`, `{{min_call_length}}`
placeholders dropped wherever they belong, plus `time_format`
(`epoch` / `epoch_ms` / `iso`) and `records_path` for where the records sit in
the response. The filter placeholders are also enforced locally, so a provider
that ignores them still yields correct trees — honouring them just returns
fewer wasted rows. Full details and examples in `docs/service.md`.

If one database is reached through several endpoints **partitioned by phone
prefix** (endpoint A for `+1…`, endpoint B for the rest), give the provider
`routes` instead of a `source` — each route names its `prefixes` and `source`,
sharing one `fields` mapping. A single build then routes each number to its
endpoint as the tree crosses prefixes. A number matching no route is reported
in the build's progress and left unexpanded rather than failing the build — a
foreign number two hops out is a normal thing for a cascade to do. See "One
provider, partitioned by prefix" in `docs/service.md`.

When a provider rejects a request, the job fails with the provider's own
explanation (its response body, not just the status line). Logs are structured
for production: set `CALLTREES_LOG_FORMAT=json` (the docker default) for one
JSON object per line that Filebeat ships straight to Elasticsearch, with a
`job_id` on every record so a failed build is one filter to investigate. See
"Logs" in `docs/service.md`.

### Layer summaries (experimental)

Optional, off by default: one short sentence per hop of a tree — *"John called
3 taxi drivers and his brother"* — written by Claude from the free-text
identification on each party, which is where the roles, employers, areas and
family relationships live. A *hop* is one expanding party and everyone it
reached in one step, so each sentence is about one caller rather than a whole
tier.

```bash
cd backend
cp config/llm.example.json config/llm.json    # then set your key / endpoint
pip install -r requirements-llm.txt           # the one optional dependency
```

Then tick **Summarise each layer** in the UI, or send `"summarize": true` with
the build. Everything about the model — which one, the endpoint, effort, batch
sizes, the prompt — lives in `config/llm.json` with the same `${ENV_VAR}`
interpolation as `providers.json`, so retuning it is an edit and a restart. Set
`base_url` to an Anthropic-compatible gateway when the deployment cannot reach
`api.anthropic.com`, which on these networks is the normal case.

A broken or unreadable `config/llm.json` turns the feature off and says so in
the log; it never stops the service. Delete it (or set `"enabled": false`) and
the feature disappears completely — no summaries, no dependency needed, and the checkbox is hidden
rather than shown greyed out. **A summary that fails never fails the build:**
the forest is the product and the sentences are a commentary on it, so an
unreachable endpoint costs you a paragraph, not a run. Read them as a lead, not
as evidence — the underlying calls are always right there beside them.

### Identity cards

Optional, off by default: a directory service is asked who each number belongs
to and answers with a **card** — a picture, a display name, a line of context,
tags, and however many labelled fields it wants to send. The card's name is
then what every view calls that party, and the whole card is laid out in the
details panel beside the forest.

```bash
cp backend/config/identity.example.json backend/config/identity.json   # then point it at your directory
```

Tick **Identify numbers**, or send `"identify": true`. Two things are worth
knowing before you wire a service up:

- **Every key you send shows up.** Only the keys named in the config get a
  place of their own; every other key in the row becomes a labelled field, in
  the order it arrived. Adding a field to what your directory returns needs no
  change here — send it and it appears.
- **Pictures are carried, not linked.** The HTML page makes no external
  requests, so a photo URL is fetched once at build time and written into the
  page as a `data:` URI (`inline_photos`, capped by `max_photo_bytes`). A photo
  that is too big, unreachable or not an image is left off — it is a picture,
  and no picture is worth failing a build for.

### What was said on the call

Optional, off by default: a speech-to-text service returns per-call segments,
and they appear **in the call's own details** — click any call and the
transcript is there, laid out as the conversation it was: bubbles, one side per
speaker, the offset into the call tucked under each turn. It sits with the call
rather than in a view of its own, because a transcript is only ever *about* one
call and a separate tab made you pick the call twice.

```bash
cp backend/config/transcripts.example.json backend/config/transcripts.json
```

Tick **Fetch transcripts**, or send `"transcribe": true`. Segment times are
offsets from the start of the call in seconds (`time_scale` converts an engine
that answers in milliseconds), and speaker labels are the **engine's** — each
run of turns is tagged with the label the engine gave it, and the sides are
only a way of separating them on screen. Nothing claims which of the two
numbers was speaking, because a mapping the engine did not make is a guess.

A build's sweep is capped, because transcribing a 400-call forest up front is a
long wait for text nobody has opened. Any call it did not cover has a **Fetch
transcript** button in its details, which pulls just that one from
`GET /api/builds/{id}/transcript/{call_id}`. The filter box searches transcript
text too, so a call can be found by something said on it.

Builds run as **async jobs**: `POST /api/builds` validates immediately and
returns a job id; poll `GET /api/builds/{id}` (or subscribe to `/stream` for
live progress), then fetch `/result?format=html|json|csv|dot|tree|unicode`.
Interactive API docs at `/docs`. Details: `docs/service.md` and
`frontend/README.md`.

**You do not have to wait for a build to finish to look at it.** The forest is
published after every expansion step: the first layer appears as soon as it
exists and the rest arrive on top of it, so a slow provider is a picture that
grows rather than a progress log that might be stuck. The page carries a
standing "still building" banner while that is true — an unfinished forest must
never be read as a finished one — and the page is loaded once, with later
layers pushed in as data, so a landing layer never costs you the tab you were
on, the numbers you dragged, the call you selected or where you had scrolled
to. Scripts can ask for the same thing with
`/result?format=html|json&live=true`.

**And you do not have to fetch the same calls twice.** Once a build has run,
**Re-run on these calls** runs the whole pipeline again over the rows it
already has: a different window, different filters, the other direction, or a
commentary you did not ask for the first time — with no provider traffic and no
waiting. It cannot reach calls that were never fetched, so widening the range
finds *less*, not more; a genuinely new question is still a new build. Over the
API it is `{"from_build": "<job id>", "params": {...}}`.

The UI and the HTML page are available in **English and Hebrew**; the switch is
in the header, and choosing Hebrew turns the whole interface right-to-left —
including the graph, which mirrors so a tree grows outwards from its seed in the
reading direction. `/result?format=html&lang=he` renders the same page for a
script or a download. The data formats are unaffected.

## The parameters

| Parameter | Meaning |
|---|---|
| `start_time`, `end_time` | Search range. Root calls are those overlapping `[start_time, end_time]`. A wide range surfaces several roots per seed, which become several trees only where they are genuinely separate — see [one call, one place](#one-call-one-place). |
| `time_difference_between_calls` | Linking window, seconds — the max gap between consecutive calls in a chain. Independent of the range: it does not widen or narrow root search, and the range does not loosen it. It also decides which **roots** belong together. |
| `phone_numbers_expansion` | Seed numbers: tree **sinks** when up, **sources** when down. Optional when `phone_numbers_circle` is set — every circle number then seeds a tree. |
| `phone_numbers_exclude` | Deny-list: calls whose linked party is one of these are dropped, so the number never enters or expands a tree. |
| `phone_numbers_circle` | Closed circle: when set, trees may only contain these numbers (plus the seeds). Also a big optimization — see [circle searches](#closed-circle-searches). The deny-list wins where they overlap. |
| `is_tree_up` | `true` = many callers → one (backwards). `false` = one → many (forwards). |
| `max_layers` | Expansion **steps**. A tree has `max_layers + 1` tiers of calls. |
| `minimal_call_length` | Drop calls shorter than this, seconds. |
| `maximal_call_length` | Drop calls longer than this, seconds. `0` means no ceiling. Not `max_call_duration`: this filters what enters the forest, that only widens what gets fetched. |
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

### One call, one place

Within a seed, **a call appears in exactly one tree, exactly once**. Reading the
same event twice is worse than missing it: two findings that are really one
finding are two people-hours of someone reconciling them. Three rules keep that
true, and none of them throws anything away.

**Roots within the window are one episode.** A wide range finds every root call
in it, but roots no further apart than `time_difference_between_calls` are one
burst of activity, not one tree each. The seed working through five numbers in
two minutes is one tree with five root calls; the same seed ringing someone an
hour later is a second tree. The same rule folds a pair that spoke repeatedly
into one tree rather than one tree per call.

**A pair speaking more than once says so.** Every call carries where it falls in
the run between those two numbers *in that tree* — `×2/3` in the HTML views,
`[repeat 2/3]` in the text one, `repeat_index` / `repeat_count` in JSON and CSV.
Counted per tree, so the same pair in a later episode starts again at 1.

**A call several parents reached is linked twice, never copied.** Expansion
materialises each call once; a parent that reaches an existing call records the
link on itself (`also_links_to`) instead of growing a second copy of that call
and everything beneath it — and the two branches then belong to one tree. The
graph view draws calls as edges between numbers, so it shows this as it is; the
indented views place the call once and name the extra link, clickable through to
where it sits.

Expansion never walks *up* to find a call's other parents — only calls already
reached from a seed are linked. Hunting parents would have no natural stop.

Seeds stay independent: two seeds are separate analyses, so a call may appear
under each. Each seed's forest is meant to read on its own.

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
`RemoteCallSource` in `backend/src/calltrees/engine/sources/remote.py`: take a list of
numbers, return records for all of them, raise `RateLimited` on a 429).

### Closed-circle searches

When the investigation is about a known group, set `phone_numbers_circle` and
trees are restricted to those numbers. That is also the strongest optimization
available: since every number a tree can ever contain is known **before the
first request**, the builder prefetches the whole circle in one batched fetch
and every layer is then answered from the exact per-number cache. Round trips
stop scaling with tree depth entirely:

|              | normal walk                       | with a circle          |
|--------------|-----------------------------------|------------------------|
| round trips  | one batch per layer, sequential   | `⌈circle ÷ chunk_size⌉`, concurrent |

The circle also reaches HTTP providers as the `{{circle}}` body-template
placeholder, so a provider that supports filtering by the other party returns
only rows that can possibly link.

## Measuring performance

Every finished build reports how much it cost: the job view (and the UI's
*performance* block, under the result tiles) carries the wall-clock **runtime**
and the source's fetch counters — **requests** sent to the provider, numbers
answered from **cache**, batched **lookups** (≈ one per layer), distinct
numbers **queried**, and **rows** received. Local file sources report the same
shape with requests/cache at zero, so a case is comparable across sources.
Routed providers report the sum over their endpoints.

For systematic testing — many use cases, against the real providers on your
internal network — there is a benchmark harness:

```bash
# Run a suite of cases against a deployment, save the measurements (from backend/)
python tools/bench.py run config/bench-cases.example.json -o baseline.json \
    --base-url http://calltrees.internal:8000 --api-key "$KEY" --label "v1.0"

# The same suite against another deployment (or another version)
python tools/bench.py run config/bench-cases.example.json -o current.json \
    --base-url http://localhost:8000 --label "working tree"

# Side by side: runtime and request deltas, and whether the output matches
python tools/bench.py compare baseline.json current.json
```

`tools/bench.py` is standard-library-only — copy the one file anywhere Python
3.11+ runs, no installs. A cases file is a list of named `POST /api/builds`
bodies (so anything the API accepts can be a case) plus a default `base_url`
and `repeat`; each case runs several reps and records median/min/max runtime,
the query counters and the result summary. Results files are stamped with the
service's own `/api/health` version, your `--label` and a timestamp, so they
stay self-identifying.

`compare` prints per-case runtime and request deltas — and checks **output
equality**: a faster run that changes the resulting trees is flagged
`DIFFERS` and the command exits non-zero, because that is a regression, not a
win. Older service versions that predate some counters show `—` and fall back
to client-measured time, so comparing against a previous release works.

To benchmark against a previous version of this repo locally:

```bash
git worktree add ../calltrees-old <old-rev>
# start it on another port, run the same cases file against both, compare
```

`config/bench-cases.example.json` ships ready to run against `local-sample`
and covers the shapes worth measuring: deep chains, hub fan-out (with and
without `fan_out_limit`), down-trees, wide ranges, multi-seed, and a
circle/no-circle A/B pair.

## Output formats

Fetch a finished build as `?format=` on the result endpoint — `tree` (default),
`unicode`, `json`, `csv`, `dot`, or `html`.

- **html** — interactive, six views over the same forest. One file, no external
  requests. This is what the web UI shows, and the only view it shows: the other
  formats are for scripts and pipelines, and were a worse way to read a forest
  than the page that already has all six views in it.
- **csv** — one row per call with a `parent_call_id`, plus `repeat_index` /
  `repeat_count` and `also_links_to`, for pivoting in a spreadsheet.
- **dot** — Graphviz, if you want to lay the forest out properly. One cluster
  per tree; links outside the spanning tree are dashed.

### Reading the HTML view

| View | For |
|---|---|
| **Graph** *(opens here)* | The social picture, on a canvas you can rearrange: **each node is a number/person, each edge is a call**, arrow from caller to receiver. Because edges are calls rather than parent-child links, this is the view that shows the data as it is — a call several parents reached is one edge, drawn once. Repeated calls between the same pair join into one edge tagged `×N`; edges carry the gap to their parent call; every tree is its own subgraph (unrelated trees never fuse through a shared number) captioned with when it started, how long it lasted and how many root calls it began with. **Drag any number** to pull it clear of its neighbours — edges follow, the arrangement survives switching views, and *Reset layout* puts everything back. Drag the background to pan; click it to put everything down. |
| **Cards** | The same graph at a size that shows a *person* rather than a shape: every number drawn as its identity card — face, name, role, tags, and how much they talked. Same edges, same dragging, same zoom. |
| **Tree** | Exact detail, one call per line — and never the same line twice. Collapsible; collapsed parents show how many calls and how many layers are folded underneath. A pair that spoke more than once is tagged `×2/3`; a call another parent also links to is named as `↳ also links to #id`, clickable through to where it sits. |
| **Timeline** | When each call happened, against a shared axis. |
| **Table** | Every call as sortable rows, including the gap column. |
| **Analysis** | Which part of it to open first. Busiest numbers split by which side of the call they were on, when the calls happened, how closely they followed one another, how long they were, and every tree ranked in a table you can click to focus. The filter box is a lens here rather than a highlighter — the numbers are computed from the calls it leaves. |

Identifications lead, numbers follow. When a provider maps `caller_name` /
`receiver_name`, every view puts that text first and in the primary style, with
the phone number under it a size down — it is what a reader recognises, where
the number is exact but has to be read digit by digit. Where a party has no
identification the number leads instead, in the same primary style, so no row
looks like it lost a line. Search matches both.

Because the field is free text it runs long, so the views show its **first few
words** with an ellipsis and **hovering brings back the whole thing** in the
tooltip every view already pops. Nothing is lost by it: search still matches the
full text, and `text`, `csv`, `json` and `dot` are never shortened, since none
of them has a hover to recover it from. Durations everywhere pick the unit that
fits — seconds, `2m 5s`, `2h 12m`, `1d 1h`.

Two things run through every view:

- **The gap** — seconds between a call and the parent it extends, which is the
  quantity [the linking rule](#how-two-calls-link) actually tests. Shown on tree
  rows, on graph edges, and as a table column. **Overlaps are labelled, not
  hidden**: a negative gap means the calls were concurrent, which links on
  purpose and is usually the interesting case.
- **Selection** — two questions, two answers, and a selection survives switching
  views either way:
  - **Click a number** (in the graph) to ask *how did this reach the seed?* Every
    call on a path between the two lights up, and the chain is listed with the gap
    at every hop. Confined to the tree you clicked in — the same number in another
    tree is a different episode and stays dim.
  - **Click a call**, in any view, to ask *what else did these two say to each
    other?* Every call between the same pair lights up, across every tree — the
    run the `×N` edge badge counts — in either direction, because A calling B and
    B calling A is one relationship.

- **Enlarge** — one button fills the screen with whichever view is showing, so a
  wide forest is not read through a panel on a page. Real fullscreen where the
  browser grants it, an overlay filling the frame where it does not, `Esc` back
  either way. The graph adds **zoom** to the same idea: in, out, and *Fit*,
  which scales the whole forest to the panel — a forty-number subgraph is
  unreadable at 100% and a two-number one is unreadable at 60%. Ctrl/⌘-scroll
  works too, and dragging a number stays exact at every level.

**The details panel** beside the views is the answer to reading rather than
glancing. Click a call, a number or a tree caption and everything about it
stays on screen until you pick something else — the tooltips are still there
for the glance, but they cannot be read from, compared or copied out of, and
they vanish at the moment you want a second look. The panel also carries what a
tooltip has no room for at all:

- **the identity card** behind a number — the picture, the name, the tags and
  every field the directory sent;
- **why a score is what it is** — the fold stated in words ("88 is the average
  of the 12 scored calls in this tree, of 40") and then the calls it was folded
  from, highest first and clickable, so *why is this at the top* takes you to
  the call that put it there;
- **the logics applied to the call** — each named rule the scorer ran, with
  what it scored, on the same scale as the call's own number. A rule that fired
  without a score of its own says *fired* rather than showing an empty bar,
  because an empty bar reads as a judgement of nothing;
- **what was said on the call**, as a conversation — bubbles, one side per
  speaker, times tucked under each turn.

A tree's score is the **average** of the calls in it — a tree is a body of
evidence and its number should describe the body, not its loudest member. Set
`aggregate` to `max` in `config/scoring.json` when the score is a *flag* rather
than a character and one notable call must not be diluted, or to `sum` when
size should count. Either way the coverage sits beside the number (`from 3 of
40`), because an average folded from a twelfth of a tree deserves to be read as
one.

A call the scoring service could not be **asked** about is drawn in its own
colour, not the same grey as one it was asked about and had no opinion on: a
failed lookup is a fault in the plumbing, and reading it as a dull tree is the
one mistake a scored forest must not invite. Both colours are configurable.

**If your scorer runs named rules, say so and they show up.** Point
`response.logics_key` at the list each row carries and every call gains a
breakdown: which logics were applied and what each one scored. It arrives in
three shapes — rows of `{"logic": ..., "score": ...}`, a bare object mapping
name to score, or bare names with no numbers — and anything else inside a rule
(a threshold, the value it observed, a rule version) comes through as a
labelled field, so a reader sees not just that a rule fired but what it saw.
Logics are kept even for calls the service returned no overall score for: a
rule that fired is a fact about the call either way.

They show up in two places, and the second is the one that earns its keep. In a
call's details you get the breakdown behind that number. In **Analysis** you
get every logic ranked across the calls on screen, with how often it fired and
its average — which is the only way to notice that a rule fires on nearly
everything and is describing your dataset rather than your case. Click one to
narrow the whole view to the calls it fired on.

Where a scoring service scopes its answers by case, batch or dataset, put
`{{package_id}}` in its url, a header or its body template and fill in
**Package id** beside the scoring switch. It is percent-encoded into a url, so
an id containing a slash stays one path segment; and a service configured to
expect one is never asked without it.

**A forest of forty trees is not read by scrolling past thirty-nine of them.**
Each tree's caption is three controls: fold it away, select it, or **focus** it
— one tree on its own, in every view, so switching tabs keeps you where you
were. A depth control opens every tree down to a chosen layer and folds the
rest.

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
backend/               one deployable: the engine and the service
    Dockerfile         its image, built from this directory alone
    src/main.py        the entry point -- python src/main.py runs everything below
    src/calltrees/
        app.py         composition root: settings -> registry -> jobs -> routes
        settings.py    environment variables -> Settings
        log.py         logging setup
        exceptions.py  service errors, translated to HTTP statuses in api/
        api/           PL: routes, schemas, auth, SSE progress
        registry/      DAL: your providers -- how to reach each, how it names fields
        jobs/          BL: background execution -- Job, store, worker pool
        builds/        BL: one build -- pick source strategy -> run engine -> render
        engine/        BL core + DAL: parsing, linking rule, tree builder, metrics,
                       and sources/ (local, remote, rate limiting)
        render/        output formats: text, json/csv/dot, html (+ assets/)
    tests/             one pytest suite: engine + HTTP API
    tools/             fixtures, the viewer smoke test, the bench
    config/            providers.json -- the registry of your CDR providers
    mocks/             a stand-in per outside service, for running with no network
frontend/              the other deployable: the React UI, over HTTP only
    Dockerfile         nginx serving the built bundle
    docker-entrypoint.sh   writes config.js from the environment at start-up
deploy/openshift/      two Deployments, two Services, two Routes
docs/                  why the design is the way it is
```

Nothing in `backend/` imports from `frontend/` or the other way round: the only
edge between them is HTTP, and each image is built from its own directory, so
neither build context can even see the other's files.

A request flows PL → BL → DAL and back: `POST /api/builds` → `BuildService`
resolves which provider and queues a job → the worker runs the engine, which
pulls calls through a `CallSource` → the result renders in the format the
client asks for. `docs/architecture.md` explains why the boundaries fall
where they do.

## Licence

MIT — see `LICENSE`.
