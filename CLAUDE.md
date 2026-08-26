# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

`calltrees` builds **call trees** from call detail records (CDRs): chains of calls linked in time that either converge on a number (up-tree, "who fed into it") or diverge from one (down-tree, "how it spread"). Given seed numbers and a `start_time`/`end_time` search range, it links calls into trees and renders them as text, JSON, CSV, DOT, or a self-contained interactive HTML page. A wide range can surface several unrelated trees per seed, not just one.

**The repository is two deployable things, and the directories say so.** `backend/` is the analysis engine + FastAPI service (`backend/src/calltrees`, analytics under `calltrees.engine`, the HTTP layers as sibling packages) with its own `Dockerfile`, `pyproject.toml`, tests, tools, config and mocks; `frontend/` is the React UI with its own `Dockerfile` and nginx config; `deploy/openshift/` holds the manifests that run them as two Deployments. Nothing in one imports from the other — the only edge between them is HTTP, plus one development borrow (`backend/tools/viewer_smoke.mjs` uses the frontend's jsdom).

The backend's single entry point is `backend/src/main.py`, which runs uvicorn; all runtime configuration is `CALLTREES_*` environment variables. Python dependencies live in `backend/requirements.txt` (fastapi, uvicorn, pydantic); dev/test tools in `backend/requirements-dev.txt`.

**Neither image knows where the other is.** The UI reads its API address at *run time* from `window.__CALLTREES__` (written into `config.js` by `frontend/docker-entrypoint.sh` from `CALLTREES_API_BASE`), so one image works in any namespace; empty means same origin. The backend binds `CALLTREES_HOST` — an interface of its own pod, never the Service or Route name in front of it. Both topologies are supported by the same two images: two Routes with the browser calling the API directly (what `deploy/openshift` sets up, and it needs `CALLTREES_CORS_ORIGINS`), or one Route with nginx proxying `/api` (what `docker compose` does, via `BACKEND_URL`).

One hard design constraint shapes the output: **offline output.** HTML output inlines all JS/CSS; it makes no CDN, font, or XHR requests. The environments this runs in cannot reach the internet, and a chart that silently fails to load is worse than none.

## Commands

**Every backend command below runs in `backend/`**, every frontend one in `frontend/`. That is the whole cost of the split, and it buys build contexts that cannot reach each other's files.

```bash
cd backend
python3 -m venv ../.venv && source ../.venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt

PYTHONPATH=src pytest tests -q            # whole suite (core + API)
PYTHONPATH=src pytest tests -k linking    # subset

node --check src/calltrees/render/assets/viewer.js   # syntax-check the viewer

# Drive the viewer in a real DOM -- every view, a selection of each kind,
# folding, focusing, the filter, and a payload replaced mid-build. Needs
# `cd ../frontend && npm install` for jsdom, which is the one thing the
# backend borrows from the UI.
PYTHONPATH=src python tools/viewer_payloads.py build/viewer-fixtures
node tools/viewer_smoke.mjs build/viewer-fixtures

# The service -- the one entry point (config via CALLTREES_* env vars)
cp config/providers.example.json   config/providers.json     # then edit
cp config/scoring.example.json     config/scoring.json       # optional: tree scores
cp config/identity.example.json    config/identity.json      # optional: identity cards
cp config/transcripts.example.json config/transcripts.json   # optional: speech to text
python src/main.py                        # API on :8000, /docs for API docs
CALLTREES_LOG_LEVEL=debug python src/main.py   # logs every outgoing provider body

# Mocks -- one stand-in per outside service, see backend/mocks/README.md
#   mocks/sample-records.json  a CDR provider (wired as `local-sample`). Day 0
#     is what the UI's default parameters build, and holds the runs of repeated
#     calls and the one over-long call, so the default search shows them.
#   tools/transcript_shapes.py regenerates the three derived transcript mocks
#     from mocks/transcripts.json -- one corpus, four encodings, never hand-synced
#   mocks/scores.json          the scoring service's answer for those calls.
#     Reached by pointing scoring.json's `url` at file:///abs/path/to it --
#     urllib reads a file: URL and ignores the body, so no file mode was
#     needed and the client/fold/colours run as they do over HTTP.

# Lint / types (still in backend/)
ruff check src tests tools
mypy       # strict; files = src/calltrees, service excluded, per pyproject

# Frontend
cd ../frontend && npm install && npm run dev   # :5173, proxies /api to :8000
BACKEND_URL=http://localhost:8077 npm run dev  # point at another backend port
npm run build                                  # dist/, what the UI image serves

# Both, as the two containers they deploy as
docker compose up --build                      # UI on :8080, proxies /api
docker build -t calltrees-backend ./backend    # each from its own context
docker build -t calltrees-frontend ./frontend
```

CI (`.github/workflows/ci.yml`) is grouped the same way: the backend suite on 3.11/3.12 × ubuntu/windows with a smoke import, the viewer syntax check, ruff/mypy, the frontend build, and both images built from their own contexts — which is also the check that neither has grown a dependency on the other's files.

**Deploying** is two Deployments, two Services, two Routes: `deploy/openshift/` holds the manifests, a `deploy.sh` that wires them to each other, and a README covering the ConfigMap, CORS, the arbitrary-UID rules both images are built for, and the one-Route alternative.

## Architecture

The package tree reads in pipeline order — `backend/src/main.py` → `app.py` (composition root) → `api/` → `registry/` → `jobs/` → `builds/` → `engine/` → `render/`. Inside the engine, strict one-directional dependency flow (see `docs/architecture.md`):

```
domain ──▶ parsing ──▶ sources ──▶ builder ──▶ metrics ──▶ render
   │                          ▲                                 
   └──────── linking ─────────┘   config ──▶ source_factory ────┘
```

Nothing points back up. `domain` and `linking` import nothing from the package but each other, so the analytical core can be tested without touching a file or socket.

The engine's modules (`backend/src/calltrees/engine/`):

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

**A job's `phases` say which part is still running.** One `status` covers up to five waits — the forest, then scores, cards, transcripts, summaries — and the forest lands first, so the screen looks finished while three services are still being asked. `Job.plan_phases` declares the requested parts as `pending` *before* any of them runs (a part that only appeared once it started could not be told from one already finished), and each fetcher returns its own `(PhaseState, note)`. **`skipped` and `failed` are different states and must stay different**: nobody asked, versus asked and unanswered. Merging them turns an outage into a finding, which is the same mistake the scoring colours exist to avoid. `BuildService._phase` is the belt and braces — an exception on the way through marks the part failed rather than leaving a pill spinning forever over something that stopped.

### Live builds (a forest you watch, not a wait)

`build_trees(..., on_layer=...)` publishes the forest after every expansion step — regrouped and repeat-marked, so what a caller gets is a legitimate forest that merely stopped early. `BuildService` turns each into a payload (`as_dict()` + metrics) on the job (`Job.record_partial`, `partial_seq`), and `GET /result?live=true` renders it (`LIVE_FORMATS` — html and json only; the rest would need a `BuildResult` to walk, and a CSV of half a forest looks like a whole one). A finished job ignores `live` and serves its real result, so the flag only ever *adds* an answer where there was a 409.

Three rules hold this together:

- **The payload says it is partial.** `BuildResult.partial` → `"partial": true` → a standing banner in the viewer. A half-built tree read as a finding is the failure mode this feature could introduce, and the only defence is saying so everywhere.
- **Publishing must not change the build.** `_regroup` **assigns** `roots_merged` rather than accumulating it — a counter that added up would multiply itself by the number of times anyone looked. `backend/tests/test_live.py` compares a watched build against an unwatched one, byte for byte.
- **The page loads once.** The React app sets `srcdoc` for the first snapshot and pushes every later one as `postMessage({type: "calltrees:data"})`; `viewer.js:ingest()` swaps the payload and rebuilds everything derived from it while leaving view state (tab, dragged nodes, selection, focus, folds, filter) alone. Re-setting `srcDoc` per layer would reload the frame and cost the reader all of that, at exactly the moment they are watching. **Nothing in the viewer may capture `data` in a closure** — read the variables `ingest` maintains.

### Re-running on calls already fetched

`{"from_build": "<job id>"}` is the fourth `SourceStrategy` (`PreviousBuildStrategy`), which is the whole trick: the calls become a `LocalCallSource` and the same builder runs the same pipeline, so nothing downstream knows. A re-run costs no provider traffic, which is what makes "the same question, differently" a millisecond loop instead of a rate-limited minute.

Only the calls that build **kept** are available, so widening the range or raising `max_layers` finds *less*, not more. That is the honest trade and it is documented in the request schema and the UI hint — a re-run must never look like it reached data it cannot. The job must be finished (a re-run against a moving dataset is reproducible by nobody), and a bad `from_build` is a `ConfigError` → 400 on the POST, not a failed job: the id is an *input* to this request.

### Identity cards, and transcripts

Two more optional services, split exactly like the scores — `engine/identity.py` and `engine/transcripts.py` are pure (plan what to ask, fold what comes back, stdlib only); `identity/` and `transcripts/` hold the config and an HTTP client; the engine never imports them. Both attach to `BuildResult` after the build and both `as_dict()` only when non-empty.

- **A card is open on purpose.** Only the keys named in `backend/config/identity.json` get a place of their own (photo, display, subtitle, tags, note); **every other key in the row becomes a labelled field**, in arrival order. Adding a field to what a directory returns must not require a release here — that is the feature.
- **Pictures are carried, never linked.** The HTML output makes no external requests, so `inline_photos` fetches a remote photo once at build time and writes it in as a `data:` URI, capped by `max_photo_bytes`. Unreachable, oversized or non-image: left off. It is a picture.
- **Segment times are offsets from the start of the call, in seconds** — never epochs. That is what engines emit and the only form that survives a CDR clock disagreeing with the audio's; `time_scale` converts an engine that answers in milliseconds. They are **`None` where the service gave none**, and None is not zero: a shape that carries no times would otherwise have every turn claiming 0:00, which is a measurement nobody made. The viewer draws **wall clock** — the call's own `start` plus the offset — so a turn lines up with every other time on the page, and keeps the measured offset in the tooltip; where there is no offset it draws nothing at all. Adding is a *view* step on purpose: the stored quantity stays the one the engine actually measured, so a CDR clock corrected later corrects every transcript with it.
- **Speaker labels are the engine's, and a party is a statement somebody made.** Nothing here *infers* that a label is one of the call's two sides — a mapping nobody made is a guess, and a guess about who said what is the worst kind to make quietly. But where a service's channels ARE the parties (which is exactly what "the A field and the B field" means to a telephony vendor), `response.speaker_parties` says so — `{"A": "caller", "B": "receiver"}` — and each segment carries `party`. The viewer then names that side with `displayFor(number, ident)`, the same card→identification→number preference every other view uses, and puts the number and the engine's own label in the tooltip. Empty `speaker_parties` (the default) means the label stays the engine's and the view claims nothing. The seat is the party, not the label, so the caller does not swap sides between one call and the next.
- **Three response shapes, one `Transcript`.** Timed `segments` is the rich one; whole `text` becomes a single segment; and **one field per side of the call** (`response.a_text_key` / `b_text_key`, cut on `response.turn_separator`, default `"#stop#"`) is what a lot of telephony vendors answer with — the two fields are read alternately, A first, back into ordinary segments. The separator is config and never assumed: guessed wrong it glues two people into one turn silently. Both sides are split *first* and paired **by index**, because a side that sat a turn out leaves an empty piece, and dropping it as you walk shifts every later line onto the wrong speaker — a transcript that reads perfectly and is wrong throughout. The shape is off while both keys are `""`, and loses to `segments` where a service sends both. `backend/mocks/transcripts-two-field.json` is the same corpus in it.
- **One call, several languages, one request.** A service that transcribes *and* translates answers with an array per language, identically shaped: `response.languages` names each `list_key` and the `language` it holds (plus an optional `label` for the switch). The first entry is primary and the rest ride along as `Transcript.alternates` — one call is one conversation, so a book keyed twice over would make every existing reader choose. `as_dict()` emits `alternates` **only when there are any**, so a single-language deployment produces the payload it always did. A language missing from an answer costs that language and nothing else; only an answer with none of the configured arrays is an error. In the viewer the switch sets a *page* preference (`speechLang`), not a per-call one, and a call with no version in the chosen language shows the one it has — switching languages must never empty the panel. The filter box searches every language, so a word finds its call whichever one you are reading. `backend/mocks/transcripts-languages.json` is the corpus in this shape.
- **Rows sharing a call id are one call**, concatenated in arrival order — which is the whole of the fourth shape and the reason it needed no fourth code path. A service answering out of a database sends **a row per turn** rather than a row per call (`id, A_speaker_text, B_speaker_text`, the id repeating down the table); a field holding one turn splits into one piece and everything downstream is unchanged. Keying rows straight into a dict by id, as `_parse` used to, would have kept the *last* row of each conversation and dropped the rest silently. `a_time_key` / `b_time_key` name an optional time column per side (seconds after the call started, `time_scale` applied). **Within one row the two times decide who spoke first; across rows the order is the service's own and is never re-sorted** — it is the only party that heard the call. Without those keys the turns carry no times, because a made-up even division would look measured. `backend/mocks/transcripts-rows.json` is the same corpus again, with times.
- **An empty transcript is not a silent call.** A call the service said nothing about gets no entry at all — "nothing was said" and "nobody listened" are different, and only the second is true.
- **Transcripts alone may grow after the build.** `GET /builds/{id}/transcript/{call_id}` fetches one on demand (`cap=False`: the cap bounds a *speculative* sweep, and a call somebody opened is the opposite of speculative) and caches it back onto the result. In the app the viewer asks its host by `postMessage` and `ResultView` calls the API; the standalone page has no host, so it says so rather than offering a button that does nothing. The button lives in the call's details, beside where the words will appear.

### One reader for the optional config files

`configfile.py` holds what all four optional-feature configs need — missing file means off, `${ENV_VAR}` substitution, `_comment` stripped at every depth, unknown keys reported, and `load_or_disable`. `registry/loader.py` deliberately stays out of it: providers are not optional and a broken `providers.json` *is* fatal. `httpjson.py` likewise holds the one JSON POST the three HTTP-speaking service packages make, including putting a rejected request's response body into the message a user sees.

**Logging** (`log.py`) is structured for Filebeat → Elastic: `CALLTREES_LOG_FORMAT=json` emits one JSON object per line via `JsonFormatter`; `text` is the dev default. Correlation is via contextvars — `job_context()` / `request_context()` set a `job_id` / `request_id` that `ContextFilter` stamps onto every record, including engine worker-thread records (the engine's `RemoteCallSource` copies the context into its thread pool). Log a new event with `extra={"event": "...", ...}` structured fields, not by interpolating into the message. `RequestLogMiddleware` logs one line per HTTP request; uvicorn's own loggers propagate to our root handler (`main.py` passes `log_config=None`) so the whole stream is one format.

The React frontend **does not reimplement the visualization** — `ResultView` fetches `format=html` and renders it in a sandboxed iframe, preserving the single-renderer principle. State lives in `App.jsx`; `api/client.js` is the only module that talks to the backend.

**One palette across the seam.** The viewer has its own stylesheet — it has to, because the same page is downloaded and opened on its own — and for a while the two disagreed: the shell was blue-grey (`#f6f7f9` / `#ffffff` / `#2f6feb`) and the viewer warm off-white (`#f9f9f7` / `#fcfcfb` / `#2a78d6`). Side by side that reads as two products glued together, and no amount of spacing fixes it. `frontend/src/styles.css` now takes the same documented values, value for value, including the 14px base size — a size step at the iframe boundary is the other half of the same problem. Change one palette and change both.

### Identification vs. number

`caller_name` / `receiver_name` on the wire carry the party's **identification**: free text a provider may put anything in — a person, a role, an employer, an area, or several at once. The views never call it "name"; the wire keeps that spelling because renaming it would break every `providers.json`, the `fields` override API, and the JSON and CSV columns. If you rename it, rename all four together.

Every view **leads with the identification and trails the number**, in `.pid` / `.sid` (`.glabel` / `.gsub` in the graph). Where a party has no identification the number takes `.pid` — it is the primary, not a demoted secondary with nothing above it. Same order in `text` and `dot`: `Identification (number)`. Only the tooltips carry it unshortened; everywhere else it is the first few words (`shortIdent`), because free text runs long enough to push the timestamp off a tree row.

An identification may be in **either script whatever the UI language is**, so it is never forced to the page's direction. HTML surfaces wrap it in `<bdi>`; the graph has no such spelling in SVG, so `isRtlText()` reads the direction off the first strong character and `anchorFor()` turns that back into the box's leading edge. Force it wrong and the run's *trailing* punctuation jumps to the front — `Farah Haddad,…` renders as `…,Farah Haddad`.

### Layer summaries (experimental, off by default)

One short sentence per **hop** — "John called 3 taxi drivers and his brother" — written by Claude from the free-text identifications. A *hop* is one expanding party and everyone it reached in one step, **not** a whole layer: a layer holds calls from several different parties, and a sentence about "who X called" is only true of one of them. `HopGroup.outbound` carries the direction, because up-trees read "… called X" and down-trees "X called …".

Split so the engine keeps its rules: `engine/summary.py` is **pure** (`plan_hops` → `HopGroup`s, stdlib only, no model); `llm/` is a service package holding the config and the Anthropic client. The engine never imports `llm/`. Sentences reach the viewer as `BuildResult.summaries` (keyed `"<forest>:<tree>:<layer>:<number>"`), which `as_dict()` emits **only when non-empty**, so every existing consumer of that payload sees the shape it always saw.

**Four independent switches**, outermost first — the feature has to be hideable at every level: no `backend/config/llm.json` (or `"enabled": false`) → off for the deployment; `anthropic` not installed (it is in `requirements-llm.txt`, not `requirements.txt`) → off, with a logged warning; `"summarize": false` on the build request (the default) → off for that build; no sentences in the result → the views render nothing. `GET /api/health` reports `features.summaries` so the UI hides the checkbox rather than offering one that would do nothing.

**A failed summary is never a failed build.** The forest is the product and the sentences are commentary on it, so every error — missing package, unreachable endpoint, refusal — is caught, logged, reported in the job's progress lines, and the trees are returned. Batches ask for structured output keyed by hop id, never prose to be parsed, so a sentence cannot be attributed to the wrong hop.

Config lives in `backend/config/llm.json` rather than `CALLTREES_*` because the model, endpoint, effort and prompt are what you retune while using it. It borrows `providers.json`'s `${ENV_VAR}` interpolation, and `base_url` points at an Anthropic-compatible gateway for the networks that cannot reach `api.anthropic.com`.

**A broken `llm.json` disables the feature; it does not stop the service** — the one place this deliberately parts company with the registry, which *is* fatal on a bad file because nothing works without providers. `LlmConfigLoader.load()` still raises so callers can validate deliberately; `load_llm_config_or_disable()` is what `app.py` uses, and it logs the reason at ERROR. Anything that can only stop an optional feature must only stop that feature.

### Tree scores (off by default)

An external service scores **calls**; the forest is ranked and coloured by
**trees**. Split exactly like the summaries: `engine/scores.py` is pure
(`plan_scoring` → the distinct call ids, `apply_scores` → the fold, stdlib
only) and `scoring/` is a service package holding `ScoringConfig` and an HTTP
client. The engine never imports `scoring/`. No new dependency: it speaks JSON
over `urllib` like the CDR sources, so it has one switch fewer than summaries
(there is no optional SDK to be missing).

Two facts about the data drive the design, and both are in `apply_scores`:

- **A call id is not a position.** Seeds are analysed independently (see
  `Forest`), so one call legitimately sits under two of them. A score arriving
  for that id is fanned out to *every* tree the call occupies, not the first
  one found. This is also why batches ignore tree boundaries entirely — the
  service knows nothing of trees, so asking once per distinct id is both
  cheaper and the only shape that keeps a shared call one question.
- **The service answers about ids, not about our request.** Ids we never asked
  about are dropped (`unknown_ids`) rather than trusted — a stray score would
  silently move a tree's number — and ids we asked about that never came back
  leave their calls unscored (`missing_ids`). Nothing depends on response
  *order*, so shuffled, deduplicated or short answers all behave the same.

**Unscored is not zero.** `TreeScore.score is None` means the service answered
nothing for that tree; it sorts after every scored tree and renders in neutral
grey, never at the cold end of the gradient. `scored_calls`/`total_calls` ride
along so a view can say "from 3 of 40" — a score folded from a twelfth of a
tree should be read as one.

**And unscored is not failed.** Three states, not two (`TreeScore.state`,
`scoreState()` in the viewer): *scored*, *unscored* (asked, no opinion) and
*error* (the request carrying that call **failed**, so nobody has judged it).
The client names the ids in a failed batch (`ScoreFetch.failed`) and
`apply_scores` marks the trees holding them. Merging the last two would turn an
outage into a finding, which is why they are painted differently — and the two
answerless colours are **config** (`colors` in `scoring.json`, hex-validated
because they end up in a style attribute), deliberately off the
blue→amber→red ramp so neither can be misread as a position on the scale.

**Why a score is what it is, in three halves.** The fold is arithmetic this
tool performed, so it can always be explained: `TreeScore.contributors` carries
the calls behind the number, highest first, and the inspector makes each one a
link to the call that put the tree where it is.

The second is **logics** — the named rules a scorer applied to a call, each
with its own score (`response.logics_key`, `logic_name_key`,
`logic_score_key`). This is the part a reader can *argue with*, which is what
makes it worth more than the number it produced. Three properties matter and
each is easy to get wrong:

- **A logic with no score is a flag, not a zero.** `CallLogic.score is None`
  stays None and is drawn as the word "fired"; an empty bar would read as a
  judgement of nothing, and nobody made one.
- **Logics survive an unscored call.** They are kept against the FOREST
  (`known`) rather than against `usable`, unlike reasons — a rule that fired is
  a fact about the call whether or not anything folded it into a number.
- **Everything else in a logic row becomes a labelled field**, so a threshold,
  the observed value or a rule version reaches the screen unasked. Three input
  shapes are accepted (rows, a bare name→score object, bare names) and common
  spellings are tried after the configured keys, so most services need no
  reshaping at all.

They appear twice on purpose: in a call's own details with each score on the
same scale as the call's, and rolled up in the Analysis view across everything
on screen — which is the only way to see that a rule fires on nearly every call
and is therefore describing the dataset rather than the case. Clicking one
there types it into the filter, which `textKey` already searches.

The third is optional and free-form: name `response.reasons_key` and each row's
reasons reach `ScoreReport.reasons` untouched (a string, a list, an object of
label→value, or `{label, value, weight, detail}` rows). Nothing interprets
them; a reason for a call that came back unscored *is* dropped, because it
would explain a number that does not exist. Reasons are prose about a score;
logics are structure about a call — reach for logics when the scorer runs named
rules.

**`aggregate` is config, and the default is `mean`.** A tree is a body of
evidence, so its number describes the body rather than its loudest member.
`max` is there for when a score is a *flag* rather than a character — one
notable call then cannot be diluted — and `sum` favours size. The choice is
real: `mean` ranks a small hot tree below a large warm one and `max` does the
opposite, which is why `scored_calls`/`total_calls` sits beside the number
either way.

**A graph edge is not a tree, and does not fold like one.** Consecutive calls
between the same two numbers are drawn as one arrow with a ×N badge, because
three lines between the same two boxes are not a picture anybody can read.
`bundleScore` paints that arrow with the **highest** score in the run, whatever
`aggregate` says — a tree is a body of evidence and prints "from 3 of 40" to
say so, while an arrow is a drawing decision, and averaging there hides one
loud call inside a run of quiet ones with nothing on screen to say it happened.
Nothing is hidden by showing the highest: `runOf` gives the details panel a tab
per call in the run, each with its own score and its own transcript, so the
rest of the run is one click away and the arrow's tooltip names the number it
was painted by.

**`package_id`** scopes a build to a case, batch or dataset, and reaches only
the scoring request. It is substituted wherever `scoring.json` writes
`{{package_id}}`: in the url (percent-encoded with `safe=""`, so an id holding
a slash stays one path segment rather than quietly becoming two), and raw in a
header or anywhere in a `body_template` — a header is not a URL and encoding
one would send the wrong string. Using the placeholder makes the field
**required**: `ScoringConfig.wants_package_id` is checked before anything is
sent, so a build without one is refused with a sentence in its progress instead
of a real service being asked about a package literally named
`{{package_id}}`.

In the viewer: `t.__index` is the tree's build position (what the caption
prints and what the score is filed under, 1-based — `tree_key`), `t.__score` is
its `TreeScore`, and `orderedTrees(f)` is the one place ordering is decided.
Sorting changes the order trees are *read* in, never what they are *called*, so
"tree 3" is the same tree in every view and in the JSON. All six views use it,
so switching tabs cannot reshuffle the page. `visibleTrees(f)` wraps it with
the focus filter, and is what every renderer actually calls.

**Filtering a finished forest by what it scored.** The build parameters that
drop trees (`minimal_tree_layers`, `minimal_tree_width`) are decided before a
call is fetched, and a score is not knowable then; the `Grade` bar under the
toolbar is the same narrowing made afterwards, costing no provider traffic and
undone by emptying a box. It applies to **trees or calls** because those are
different questions — a tree's folded number versus each call's own — and
**unscored is not below a minimum**: a tree the service had no opinion about is
kept until `hide unscored` says otherwise, since dropping it would read "we did
not say" as "we said low". In calls mode a filtered call is **hidden where it is
a row** (table, analysis, via `visibleCalls`) and **faded where it is a link**
(`.gout`, via `applyGradeMarks`): take a call out of the middle of a chain and
the two either side appear to link to each other, which is a claim the data does
not make. `.gcount` says what is left, because a filter that hid everything
looks exactly like a build that found nothing.

**Two orders, and the page never claims the wrong one.** `sortBy` (the `Order`
control in the toolbar) picks between the ranking — what is worth reading first
— and **chronological**, which is what happened first: `t.__t0`, the earliest
call in the tree, computed in `indexForest`. Not the root's time: an up-tree
walks backwards, so its root is the *last* thing in it, and ordering by that
would put a tree under a date no view of it shows — `__t0` is the number every
caption already prints as "started". The control is offered only where there
are scores, since without them there is nothing to choose between, and it is
view state like the folds, so a landing layer does not reset it. Every sentence
that *describes* the order follows it (`score.legend`, `score.partial`,
`an.trees`): a legend reading "ranked by score, highest first" above trees in
time order is the page lying about itself.

`t.__key` is a *different* key and is **not** a position: it is
`<forest>:<first root's call id>`. Position is not stable while a build runs —
a later layer can join two trees and shift every one after them — so keying
view state (focus, folds, selection, dragged nodes) by position would mean a
landing layer silently moved the reader onto a different tree. Keyed by a call
id, the worst case is that the state is dropped when its tree stops existing,
which is visible. The same rule holds for calls: a selection remembers a
`call_id`, never a `__vid`, because `__vid`s are reassigned by traversal order
on every re-ingest.

Config is `backend/config/scoring.json` (gitignored, `${ENV_VAR}`, example committed),
and the request/response **key names are configuration** for the same reason
`providers.json` pairs each CDR service with its own `FieldMap`. Any key
starting with `_comment` is stripped at every depth, so the example can explain
itself. A broken file disables the feature and never stops the service.

### Language and direction

English and Hebrew, and **direction is a property of the language, not a second setting** — nothing can select Hebrew and get an LTR page. Three tables, no fourth: `render/html.py:LANGUAGES` (code → dir + default title), `render/assets/viewer.js:STRINGS` (the page's own labels), `frontend/src/i18n.jsx` (the app shell, plus `api/schemas/builds.py:LangName` so the API accepts the code). The frontend's choice travels to the backend as `/result?format=html&lang=`, so switching language re-fetches the page rather than restyling it — one renderer, in every language.

Both stylesheets are written in **logical properties** (`padding-inline-start`, `text-align: start`, `margin-inline-end`), so RTL is `dir="rtl"` on the root and nothing else. Two things logical CSS cannot reach mirror explicitly in `viewer.js`: the graph's SVG (node columns are computed from the right, so a tree still grows outwards from its seed in the reading direction — mirroring the finished SVG with a transform would have flipped the labels too) and the timeline's percentages (`startEdge()` picks `left`/`right`). Phone numbers, call ids and timestamps are never translated and are pinned LTR with `<bdi>` or `dir="ltr"`; the tree row's arrow flips (`T("arrow")`) because in an RTL flex row the caller sits on the right.

`T()` falls back to English for a missing key, so a half-translation would ship silently — `backend/tests/test_render.py:TestViewerStrings` reads the asset as text and fails on any key present in one language and not the other.

### The linking rule (the core invariant)

For an up-tree, child call Q extends parent P when: `Q.receiver == P.caller`, `Q.start <= P.end`, and `P.start - Q.end <= window`. The gap goes **negative when calls overlap**, so concurrent calls link naturally. Down-trees are the mirror image. `backend/tests/test_linking.py` pins the boundary conditions — treat it as the spec.

### One call, one place (the other core invariant)

Within a seed, **a call appears in exactly one tree, exactly once**. Reporting one event as two findings is the worst failure mode this tool has, so three mechanisms in `builder.py` enforce it and none of them drops data:

- **Root grouping** (`_group_into_trees`) — trees are the connected components of what was built. Roots no further apart than the window are one episode (interval-merge on a *running* end, so a long call still holds the group together); roots whose branches meet fuse too.
- **One node per call** — the builder keeps a per-forest registry keyed by `call_id`. A parent reaching an already-known call appends to its own `also_links_to` instead of growing a duplicate subtree. Expansion never walks *up* to find other parents — that would not terminate.
- **Repeat marking** (`_mark_repeats`) — calls between the same ordered pair inside one tree get `repeat_index` / `repeat_count`, so "again" is said rather than shown.

Consequences to keep in mind when editing: the old per-branch number cycle guard is gone (one-node-per-call subsumes it, and it suppressed the very repeats that now merge); `minimal_tree_layers` / `minimal_tree_width` measure the merged tree; the graph view needs no special handling because its edges are calls, not parent-child links. Seeds stay independent — dedup is per forest.

### Why breadth-first + exact cache

Depth-first against a rate-limited service is pathological (requests scale with tree size, are sequential, and re-fetch shared numbers per branch). The builder expands one whole layer per batched request, so requests scale with `max_layers`, not result size. `search_bounds()` computes the widest time range any call could occupy *before* the first request, so every fetch uses identical bounds — the cache is exact (a number is fetched or not) and needs no interval arithmetic. `AdaptiveLimiter` uses AIMD (TCP-style: creep up, halve on 429, jittered backoff) to find an undocumented rate ceiling empirically.

## The viewer — one copy

`backend/src/calltrees/render/assets/viewer.js` is the single source of HTML rendering: `render/html.py` inlines it into the self-contained page, and the React frontend embeds that page in an iframe rather than keeping its own renderer. Don't introduce a second copy anywhere.

Six views (graph, cards, tree, timeline, table, analysis) plus two panels beside them:

- **The lineage strip** answers "how did this reach the seed", unchanged.
- **A selection is confined to one tree, whichever kind it is.** Clicking a number lights its path to the seed inside the tree it was clicked in; clicking a call lights that pair's calls — in either direction — inside the tree the *clicked call* is in, and only the two cards on it. Trees are disjoint episodes, so the same two numbers elsewhere are a different fact; painting them was worst in the graph, where a busy number holds a card in every tree on screen and clicking one call lit all of them. The tree comes from `byId[selection.call].__tree` at paint time rather than being stored on the selection, so a live build that merges two trees moves the highlight with the call. What the pair did elsewhere is still reported — as a sentence in the strip (`lin.pairElsewhere`), never as light. `callsInPair(key, treeKey)` takes the scope; omit it and you get the forest-wide set the strip counts.
- **The inspector** (`.insp`, `renderInspector`) is everything the tooltips say, *pinned*. Tooltips are right for a glance and cannot be read from, compared or copied out of, and they vanish at the moment you want a second look. Three selection kinds feed it — `pair` (a call, plus the `vid` of the one actually clicked), `number`, and `tree` — and it carries what a tooltip has no room for: the identity card, the score's arithmetic and reasons, the first turns of a transcript. Its buttons are bound by **delegation** on `.insp`, since its contents are rewritten on every selection.

`displayFor(number, ident)` is the three-step name preference — the directory's card, else the CDR's own identification, else the number — and every view goes through it, which is how one identity service improves all five at once. `cardOf` / `transcriptOf` / `scoreState` are the other accessors; none of them assumes the optional payloads exist.

Fold and focus are **view state, not data**: they survive a payload swap mid-build, which is exactly when losing your place is most annoying. `folded` is per tree key; `focus` is one tree key or null and is honoured by every renderer through `visibleTrees` / `visibleCalls`.

**A merged run comes apart in the inspector.** The graph bundles consecutive calls between the same pair into one arrow; `callTabsHtml` draws a tab per call of that run (`runOf` — same tree, same ordered pair, sorted by time, which is exactly what the bundle and `repeat_index` count), each carrying its start time and its own score. Picking one moves the whole panel — the times, the score, the logics, the words — onto that call, so a run is never read as one long call with one score and one transcript standing in for several. Tabs are bound in the `.insp` delegation and deliberately do **not** go through `pickPair`, which toggles: a tab that closed the panel when you pressed the one already open is a trap. The highlight is untouched, because it is about the pair and is already right.

**A transcript lives in its call's details, not in a view of its own.** There was a Speech tab; it was the wrong shape. A transcript is only ever *about* one call, so a tab of them made you pick the call a second time to read what a click had already selected. It is now a section of the inspector, drawn as a conversation — bubbles, one side per speaker, the offset tucked under each turn where the service measured one — because that layout is one everybody can already read. Inside a merged run the heading and the meta line name the call, since every other view calls that run by the pair of numbers.

What the layout borrows is the **shape, never the claim**: the sides are the engine's speaker labels, each run of turns is chipped with the label it belongs to, and nothing maps a diarisation id onto the caller or the receiver. The bubble colours are chrome rather than data (`--chat-*`), so they are picked for recognisability and text contrast and are not run through the palette's series checks — nothing in them encodes a value.

**The analysis tab is a lens, not a highlighter.** Its numbers are computed from `analysisCalls()` — the visible calls, minus anything the filter box excludes — so the filter re-renders it rather than dimming it. Its charts follow one small set of rules, and each is the fix for a specific failure: one hue unless the series *are* the subject (colouring bars by their own value re-encodes the length and spends the only free channel); thin marks with air left in every slot; a 2px surface gap as the separator, never a stroke; labels on the extreme only, never on every mark; and text that never wears the data's colour. The two-series chart (placed vs received) is the only one with two hues, and it therefore has a legend. Both hues are the documented categorical slots 1 and 2, validated in both modes (`--series-1` / `--series-2` in the stylesheet, adjacent CVD ΔE 24.7 light / 26.8 dark).

**Graph and Cards are one renderer at two sizes.** `renderGraphView(big)` draws both; `setGraphMetrics` picks the node box, the column pitch and the row pitch before anything is measured, and everything downstream (edge endpoints, the drag clamp) reads whichever is current — safe because rendering is synchronous and a view switch re-renders. `drawChip` is for reading a *shape*; `drawTicket` is for reading a *person* (face, name, role, tags, traffic). Dragged positions are keyed by mode as well as tree and number: a layout arranged around a 268px ticket is not the one that reads well around a 176px chip. Both are SVG rather than HTML in a `foreignObject`, because the drawing is one coordinate system that pans, zooms and drags as a unit.

**Zoom scales the drawing, not the container.** `.gwrap` carries the *scaled* size so the pan scroller knows how far it can go; `.gscale` inside it carries the transform at the drawing's own size. One without the other gives a clipped forest or a scrollbar that scrolls past the end of it. `bindDrag` divides pointer pixels by `getBoundingClientRect().width / w`, which *is* the zoom, so dragging stays correct at every level without knowing about it.

The page talks to its host by `postMessage` and works with no host at all — `calltrees:ready` / `calltrees:host` / `calltrees:data` / `calltrees:transcript`. That channel is the *only* way the page reaches the network, and the standalone file simply never uses it.

`node --check` proves the file parses and nothing at all about a click. **Run `backend/tools/viewer_smoke.mjs` after any substantial change here** — it loads the asset into jsdom with payloads the library itself built (`backend/tools/viewer_payloads.py`) and then uses it: every view, a selection of each kind, folding, focusing, the depth control, the filter, the details toggle, and a payload replaced mid-build — in both languages, and once with a payload that has no scores, cards or speech. It is not in CI (it needs `npm install` in `frontend/`), so it is on you to run it.

## Conventions

- ruff line-length 96 (E501 ignored); rule set `E,F,W,I,N,UP,B,C4,SIM,RET`. mypy strict.
- Parameter names in the domain are spelled out (`time_difference_between_calls`, `phone_numbers_expansion`, `is_tree_up`) — match the existing spelling everywhere: API, config, UI.
- `max_layers` counts expansion **steps**, not tiers: `--max-layers 4` yields five tiers.
- **`maximal_call_length` is not `max_call_duration`.** The first is a filter the analyst asked for — drop calls longer than this, `0` means no ceiling — and it rejects at parse time alongside `minimal_call_length`, counted separately in `ParseReport.too_long`. The second is "the longest call the data might hold" and only widens the range `search_bounds` fetches; setting *it* low loses calls silently. Adding a length bound means touching `TreeParams`, `parse_records`, all three call sites that parse (`source_factory`, `RemoteCallSource`, `InlineStrategy`), the API schema, `BuildResult.as_dict`'s meta, and the viewer's chip row.
- **Direction is a provider contract, not just a flag.** An up-tree asks for the
  calls a number *received* (`Lookup.TO` → `role_values[0]`, default
  `"receiver"`); a down-tree asks for the ones it *placed*. `_store` files each
  returned row under the party the lookup asked about and discards the rest, so
  a provider whose `role` vocabulary is reversed returns data, has all of it
  dropped, and yields an empty forest. **When one direction always returns
  nothing and the other works, check `role_key`/`role_values` before anything
  else** — `SourceStats.records_wrong_side` counts exactly that case and the
  build progress names it when a fetch yields nothing usable.
- Timestamps without a zone are read as UTC. National and international number forms are **not** reconciled (`05551234` ≠ `+97255551234`); convert to E.164 before loading if data mixes them.
- The test fixture is a planted cascade plus four decoys, **each rejected for a different reason** — keep that property when editing fixtures, or filter bugs become indistinguishable from linking bugs.
