# Changelog

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning follows [SemVer](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **Graph view** in the HTML output: a node-link diagram, one column per layer,
  laid out with parents centred on their children. The indented tree is precise
  but reads one line at a time; branching shape only really shows as a diagram.
  Plain SVG — a layout library could not be loaded offline anyway.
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
