# Changelog

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning follows [SemVer](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **Layer summaries, experimental and off by default.** One short sentence per
  hop of a tree — "John called 3 taxi drivers and his brother" — written by
  Claude from the free-text identification on each party, which is where the
  roles, employers, areas and family relationships live. A *hop* is one
  expanding party and everyone it reached in one step, not a whole layer: a
  layer holds calls from several parties, and a sentence about who X called is
  only true of one of them.

  Configured in **`config/llm.json`** (copy `config/llm.example.json`) — model,
  endpoint, effort, batch sizes and the prompt, with the same `${ENV_VAR}`
  interpolation as `providers.json` so the key stays out of the file. Set
  `base_url` to an Anthropic-compatible gateway on a network that cannot reach
  `api.anthropic.com`. Needs one optional dependency:
  `pip install -r requirements-llm.txt`.

  It can be hidden at four independent levels: no config file (or
  `"enabled": false"`), the `anthropic` package not installed, `"summarize"`
  left off a build request, or simply no sentences in a result. A *broken*
  config file is a fifth: it is logged and turns the feature off, but never
  stops the service — unlike `providers.json`, which is fatal because nothing
  works without it. `GET
  /api/health` reports `features.summaries`, so the UI hides the checkbox
  rather than offering one that would quietly do nothing — and a summary that
  fails never fails the build, because the forest is the product and the
  sentences are commentary on it.

### Changed
- **A party's label is an "identification", and it now leads.** The field was
  called a name, but providers put a person, a role, an employer, an area, or
  several at once into it — so every view calls it what it is. It also swapped
  places with the phone number: the identification is the primary line, bold
  and full contrast, with the number under it a size down. It is what a reader
  recognises; the number is exact but has to be read digit by digit. Where a
  party has no identification the number takes the primary style rather than
  being left as a demoted secondary with nothing above it. `text` and `dot`
  changed order to match — `Identification (number)`, where it used to be
  `number (Identification)`.

  Because the field is free text it can be in **either script whatever the UI
  language is**, so it is no longer forced to the page's direction: HTML
  surfaces isolate it with `<bdi>`, and the graph — where SVG has no such
  spelling — reads the direction off the first strong character. Forced the
  wrong way, a run's *trailing* punctuation is reassigned to the paragraph and
  jumps to the front: `Farah Haddad,…` rendered as `…,Farah Haddad`.

  The wire is deliberately unchanged: `caller_name` / `receiver_name` stay the
  `FieldMap` keys, the JSON keys, the CSV columns and the `fields` override,
  because renaming them would break every deployed `providers.json` and every
  reader of the output.

### Added
- **Hebrew, and a language switch.** The whole web UI and the HTML result page
  are translated; the toggle sits in the header and the choice is remembered.
  Picking Hebrew turns the interface **right-to-left**, and direction is a
  property of the language rather than a second setting — nothing can select
  Hebrew and get an LTR page. Both stylesheets were rewritten in logical
  properties (`padding-inline-start`, `text-align: start`), so mirroring is
  `dir="rtl"` on the root and nothing else. The two views drawn from
  coordinates mirror explicitly: the graph lays its columns out from the right,
  so a tree still grows outwards from its seed in the reading direction, and
  the timeline measures from the right edge. Phone numbers, call ids and
  timestamps are never translated and stay LTR inside an RTL line; the tree
  row's `→` becomes `←`, because in a right-to-left row that is what still
  points from the caller to the receiver.

  `GET /api/builds/{id}/result?format=html&lang=he` renders the page for a
  script or a download. The data formats take the parameter and ignore it —
  they carry data, not prose. Adding a language is three tables and no code:
  see "Adding a language" in `CONTRIBUTING.md`.

### Changed
- **Rejected rows are reported by cause, with counts**, instead of the total
  followed by one named row. `140 record(s) rejected: record 4: missing
  field(s): B_PHONE_NUMBER` read as "one row is bad" when it meant "140 are,
  here is one of them" — and said nothing about the other 139, which routinely
  fail for different reasons. Now:
  `140 of 144 record(s) rejected -- 100x missing field(s): B_PHONE_NUMBER;
  25x unreadable timestamp; 15x end_time precedes start_time`. `RecordError`
  gained a `kind` (the message minus any quoted value, so 25 different bad
  timestamps count as one reason), and `ParseReport` gained `reasons()` and
  `why()`.
- **Long display names are shortened in the HTML views** to their first three
  words (clamped at 24 characters, so one enormous word is cut mid-word rather
  than not at all), with the full name in the tooltip every view already shows
  on hover. Search still matches the full name, and `text` / `csv` / `json` /
  `dot` output is unchanged — none of them has a hover to recover it from.
  Graph node boxes widened from 150px to 176px so three words actually fit;
  the timeline's label column widens only when there are names to show.
- **A number no prefix route serves no longer fails the build.** There is no
  endpoint that could answer for it, so nothing is queried and it is not
  expanded further; the call that reached it stays in the tree, and the build's
  progress names it once (`no prefix route for 1 number(s): …`). A foreign
  number two hops out is a normal thing for a real cascade to do, and losing
  everything already found over it helped nobody. `RoutingCallSource` takes a
  `progress` callback and exposes `unroutable`; a `"default": true` route still
  catches those numbers instead if you have somewhere to send them.
- **The web UI shows the HTML view only.** The `tree` / `unicode` / `json` /
  `csv` / `dot` format buttons are gone: they were a worse way to read a forest
  than the page that already has all four views in it. `?format=` still serves
  every one of them for scripts and pipelines; Download now hands you the
  self-contained HTML page.
- **HTML viewer**
  - **Graph is the first tab and the default view** — who called whom is the
    question people arrive with, and the diagram answers it before the indented
    list does.
  - **The toolbar sticks to the top** while you scroll a long forest, so the
    tabs, the filter and the view buttons stay reachable.
  - **The graph is a canvas.** Its own scrolling surface: drag the background to
    pan around a forest wider than the frame, and click the background to clear
    the selection. Panning never turns into a text selection: the press is
    cancelled, nothing inside is selectable while the pan runs, and a selection
    made beforehand is dropped rather than dragged out across the diagram. It is not drawn any differently for it — a texture behind a
    diagram competes with the diagram.
  - **The selection strip is a fixed height and never resizes**, whether or not
    anything is selected and whatever it is showing — it says what to click when
    idle, keeps the Clear button in the DOM (invisible) so the tallest child
    never varies, and scrolls a long chain sideways rather than wrapping it onto
    a second line. It used to appear on click, which shoved every view down by
    its height at exactly the moment you had aimed at something.
  - **Enlarge** — one icon button fills the screen with whichever view is showing.
    Real fullscreen where the browser grants it (the web UI's iframe now asks
    for it), an overlay filling the frame where it does not, `Esc` back either
    way — so the button never does nothing.
  - **Numbers in the graph can be dragged.** Only the edges touching the moved
    number are recomputed; the arrangement is remembered per number per tree, so
    it survives switching views and filtering, and a *Reset layout* button puts
    everything back. A drag is not a click — 3px of movement is the line.
  - **Selection now asks two different questions.** Clicking a **number** traces
    it back to the seed, lighting every call on a path between the two and only
    inside the tree you clicked in — the same number in another tree stays dim.
    Clicking a **call** lights every call between that pair across every tree, in
    either direction, which is the run the `×N` badge counts. Clicking a call no
    longer draws the path back to the seed; clicking a number does that instead.
    A number highlights on the *press*, not on the release, and keeps its
    highlight if the press turns into a drag — the two gestures are resolved
    from the same pointer sequence rather than through a `click` listener, which
    `preventDefault()` on `pointerdown` would have suppressed.
- **A call now appears in exactly one tree, exactly once** (per seed). Reading
  the same event twice costs more than missing it, so three things changed
  together, none of which discards data:
  - **Roots within the linking window are one episode, so one tree.** A seed
    working through several numbers in quick succession, or a pair speaking
    repeatedly, used to produce one tree per root call; it now produces one
    tree with several root calls. Roots also fuse when their branches meet.
    `Forest.trees` is therefore a list of `Tree` (with `roots`, `root_count`,
    `calls`, `layers`, `width`, `cross_links`) rather than a list of root
    nodes — a **breaking change to the JSON shape**, where `forests[].trees[]`
    entries are now `{roots: [...], ...}` instead of bare nodes.
  - **A pair speaking more than once is marked, not repeated.** Each call
    carries `repeat_index` / `repeat_count` within its tree — `×2/3` in the
    HTML tree and table, `[repeat 2/3]` in the text output, columns in CSV.
  - **A call several parents reach is linked twice, never copied.** The parent
    that reached it second records `also_links_to` instead of growing a
    duplicate subtree; the graph view already drew this correctly (edges there
    are calls, not parent-child links), the tree views name it and link
    through to where the call sits, and DOT draws it dashed.
  `minimal_tree_layers` / `minimal_tree_width` now measure the merged tree, and
  the per-branch number cycle guard is gone — one-node-per-call subsumes it and
  the guard suppressed exactly the repeat conversations that now merge.
- **Job summary and metrics** gained `roots`, `roots_merged` and `cross_links`;
  the HTML summary shows `merged` and `cross links` tiles when either is
  nonzero. DOT output now wraps each tree in its own cluster.

### Added
- **Field mappings may name several keys per field**, tried in order until one
  the row actually carries is found: `"caller": ["calling_party", "a_number"]`.
  One mapping then covers a provider whose rows are not uniform — an endpoint
  that renamed a column, a feed that merged two historical formats — without a
  second registry entry per shape. A key present but null counts as absent (the
  provider that returns every column and nulls the empty ones is the case this
  exists for), and a row carrying none of the candidates is rejected naming
  every key tried. Works in `providers.json`, in a request's `fields` override,
  and in `FieldMap` directly; `FieldMap` attributes now read back as tuples,
  and `GET /api/providers` shows a list for a field with fallbacks and a plain
  string for one without.
- **Graph view** in the HTML output: a node-link diagram where **each node is a
  number/person and each edge is a call**, arrow from caller to receiver.
  Repeated calls between the same pair bundle into one edge tagged `×N` (run
  length, first/last and total talk time in the tooltip); edges are labelled
  with the gap to their parent call; each tree renders as its own subgraph —
  unrelated trees never fuse through a shared number — captioned with when the
  tree started and how long it lasted. Plain SVG — a layout library could not
  be loaded offline anyway.
- **`phone_numbers_circle`** — closed-circle searches: trees may only contain
  the given numbers (plus the seeds); with no seeds, every circle number seeds
  a tree. Doubles as the strongest fetch optimization: the whole circle is
  prefetched in one batched fetch, so provider round trips stop scaling with
  tree depth (`⌈circle ÷ chunk_size⌉` total). Exposed to HTTP providers as the
  `{{circle}}` body-template placeholder, enforced locally regardless; the
  deny-list wins where they overlap. On `TreeParams`, the API and the UI.
- **`caller_name` / `receiver_name`** — optional display names mapped per
  provider in `fields`, carried through every output format and all four HTML
  views (searchable, falling back to the bare number). Linking always uses the
  numbers.
- **Per-build performance metrics**: every source now reports fetch counters
  (`lookups`, `requests`, `cache_hits`, `numbers_fetched`, `records_received`,
  `records_rejected`; routed providers sum their endpoints), surfaced with the
  runtime in the job view and a quiet *performance* block in the UI.
- **`tools/bench.py`** — a stdlib-only benchmark harness: run a JSON suite of
  build cases against any deployment (`run`), then diff two results files
  (`compare`) with runtime/request deltas and an output-equality check that
  flags a result change as a regression. `config/bench-cases.example.json`
  ships a ready suite.

### Changed
- Durations in the HTML output pick the unit that fits the scale (`45s`,
  `2m 5s`, `2h 12m`, `1d 1h`) instead of always minutes.
- The UI's start/end times are native datetime pickers (UTC), replacing free-
  text ISO fields, and the sample dataset spans labelled per-day scenario
  bands over 10 named numbers.
- An empty `phone_numbers_expansion` is now valid **when
  `phone_numbers_circle` is set**; with neither, the request is still rejected
  before a job is created (now 400 from parameter validation rather than a
  schema 422).
- **Propagation gap shown everywhere** — on tree rows, graph edges and as a table
  column. This is the quantity the linking rule tests, and it was previously
  visible only in the aggregate metrics. Overlapping calls (a negative gap) are
  labelled rather than hidden: they link on purpose and usually matter most.
- **Lineage tracing** — click any call in any view to highlight the chain of hops
  back to the seed, with the gap at each hop. The selection survives switching
  views, and selecting inside a collapsed branch expands it.
- **Calls-per-layer profile** and a **width** stat tile in the HTML header, plus
  subtree size and depth badges on collapsed tree rows, so folding a branch no
  longer hides how much is under it.
- `minimal_tree_layers` and `minimal_tree_width`, discarding whole trees that
  are too shallow or too narrow to be worth reading. A wide search range
  surfaces every root in it, most of which are lone calls that went nowhere;
  these keep only the trees with some shape. Both filter the built forest, not
  the search — expansion is unchanged and the provider request count is
  identical. How many were dropped is reported as `trees_filtered`. Exposed on
  `TreeParams`, the `POST /api/builds` params, and the UI.

## [1.0.0] — 2026-07-20

First packaged release. Restructured from a set of loose scripts into an
installable, dependency-free package.

### Added
- `fan_out_limit`, capping children per node. A hub number — a call centre, a
  hotline, voicemail — would otherwise expand into thousands of children and
  explode the forest. Truncated nodes are **flagged**, in every output format,
  rather than silently trimmed.
- Batched, cached, adaptively paced remote source (`RemoteCallSource`).
  One request per unique number per build; AIMD pacing with `Retry-After`
  support and jittered backoff.
- `metrics` module: per-layer counts, propagation delays, hub ranking,
  overlap counts.
- Output formats `csv` (flat, with `parent_call_id`) and `dot` (Graphviz),
  alongside `tree`, `unicode`, `json`, and `html`.
- JSON config files with a `validate` subcommand that resolves and checks a
  job without running it.
- `--field-*` flags and a `fields` config block, so a different record schema
  needs no code change.
- Browser sandbox (`web/sandbox.html`) running the same algorithm in JS:
  paste or load records, adjust parameters, see trees. No server, no Python.
- Test suites for both implementations, pinned to a shared fixture.

### Changed
- Expansion is now **breadth-first**. The previous depth-first walk issued one
  request per node, sequentially, re-fetching any number that appeared on more
  than one branch — the cause of both the 429s and the long runtimes.
  Requests now scale with `max_layers`, not with tree size.
- `search_bounds()` fixes identical time bounds for every request in a build,
  which is what allows the per-number cache to be exact rather than
  range-merged.
- Children are sorted by call time, and `Call` is totally ordered, so output is
  deterministic regardless of the order a source returns rows in.
- HTTP moved from `requests` to stdlib `urllib`: the package now has **zero**
  runtime dependencies.
- Rendering consolidated on one shared `viewer.js`, inlined into HTML output
  and loaded directly by the sandbox. No duplicated viewer.

### Fixed
- A call whose interval straddled a fetch boundary could be missed; bounds are
  now widened by `max_call_duration` before slicing.
- Numbers yielding no results are cached as empty, so a fruitless lookup is no
  longer repeated on every layer.
- Records volunteered by the service for numbers that were not requested are
  discarded, so the cache never holds a partial answer.
- `</script>` appearing in record data no longer breaks out of the HTML script
  tag.

### Known limits
- National and international forms of a number are **not** reconciled;
  convert to E.164 before loading if your data mixes them.
- `max_layers` counts expansion steps, so a tree has `max_layers + 1` tiers.
- Timestamps without a zone are read as UTC.
