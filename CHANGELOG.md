# Changelog

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning follows [SemVer](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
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
