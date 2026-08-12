# Mocks

Stand-ins for the two outside services this tool talks to, so its inputs can be
looked at without either being reachable: the **CDR providers** it reads calls
from, and the **scoring service** it ranks and colours trees by.

Each is a mock of a *contract*, not of an implementation — a file in the shape
the real thing answers in.

| | mock | what it stands in for | wired up? |
|---|---|---|---|
| CDR provider | `sample-records.json` | a provider endpoint, via a `file` source | yes — `local-sample` |
| scoring | `scores.json` | the scoring service's answer | not yet — see below |

## The provider

`sample-records.json` — 68 records, 10 seeds, one scenario per calendar day so
no case bleeds into another. Already wired as `local-sample` in
`config/providers.json`; the same entry appears in `providers.example.json`.

Seeds: `+15550100001` up-tree cascade with decoys (pinned by the test suite),
`+15550200001` fan-out hub, `+15550300001` 8-hop chain, `+15550400001` /
`+15550400011` cycles, `+15550500001` down-tree, `+15550600001` overlapping
calls, `+15550700001` an exact boundary gap, `+15550800001` three unrelated
trees on one seed, plus parse-reject decoys.

## The scoring answer

`scores.json` is one score per call id, for the calls in
`sample-records.json`, in the shape `config/scoring.json` declares:

```json
{ "results": [ { "call_id": "d0-c4", "score": 99.9 } ] }
```

`list_key` / `id_key` / `score_key` name those three keys, so a service that
answers `{"data": {"scores": [{"id": ..., "value": ...}]}}` is three edits to
the config and no code. The request that earns this answer is
`{"call_ids": [...]}` (`request.ids_key`), batched `batch_size` at a time.

`config/scoring.json` currently points `url` at this file:

```json
"url": "file:///abs/path/to/mocks/scores.json"
```

No file mode was added to do that — `urllib` reads a `file:` URL and ignores
the body it would have POSTed, so the client, the fold and the colours run
exactly as they do over HTTP and only the source of the bytes differs. Every
batch reads the whole file and keeps the ids it asked about, so it stays
correct at any `batch_size`. The path must be absolute: a `file:` URL has no
working directory.

Swapping in the real service is putting its URL back, and nothing else here
changes — or, where its key names differ, editing `request`/`response` to
match, which is what those keys are for.

Four cases are planted deliberately, since they are what a real service
produces and what is worth being sure about:

- **null score** (`d5-ov2`, `d9-rep-c`) — "no opinion about this call", which
  is not a score of zero.
- **zero score** (`d6-b2`) — an actual judgement of zero, which *is* a score
  and sorts as one. The contrast with null is the point.
- **absent ids** (`d3-cycB-*`, `d7-m3*`, the parse-reject decoys) — a call
  nobody answered about stays unscored, and a tree none of whose calls came
  back scored is *unscored*: grey, sorted after every scored tree, never
  painted at the cold end of the gradient.
- **an unknown id** (`not-in-this-forest`) — what a shared endpoint answering a
  wider question than ours looks like. It is dropped and counted in
  `unknown_ids` rather than allowed to move a tree's number.

Order carries no meaning: every score is reattached by its own call id, so this
list can be shuffled, deduplicated or cut short and the forest comes out the
same.
