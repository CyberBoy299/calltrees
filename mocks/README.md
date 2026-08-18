# Mocks

Stand-ins for the four outside services this tool talks to, so its inputs can be
looked at without any of them being reachable: the **CDR providers** it reads
calls from, the **scoring service** it ranks and colours trees by, the
**identity directory** it puts faces to numbers with, and the **speech service**
it reads calls from.

Each is a mock of a *contract*, not of an implementation — a file in the shape
the real thing answers in.

| | mock | what it stands in for | wired up? |
|---|---|---|---|
| CDR provider | `sample-records.json` | a provider endpoint, via a `file` source | yes — `local-sample` |
| scoring | `scores.json` | the scoring service's answer | see below |
| identity | `identities.json` | the directory's answer | see below |
| speech | `transcripts.json` | the speech service's answer | see below |
| speech | `transcripts-two-field.json` | the same answer, one field per side | see below |

All three answer files are wired the same way, and it is worth understanding
once: `config/<feature>.json` points `url` at the file with an **absolute**
`file:` URL. No file mode was added to do that — `urllib` reads a `file:` URL
and ignores the body it would have POSTed, so the client, the fold and the
views all run exactly as they do over HTTP, and only the source of the bytes
differs. Every batch reads the whole file and keeps the ids it asked about, so
it stays correct at any `batch_size`.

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

`config/scoring.json` points `url` at this file (see the note above about
`file:` URLs; the path must be absolute, since a `file:` URL has no working
directory).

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

There is a fifth state this file cannot show, because a `file:` URL never
fails: a call whose **request** failed is *not* the same as one the service had
no opinion about, and it is painted in its own colour rather than the same grey
(`colors.error` in `config/scoring.json`). Point `url` at a port with nothing on
it to see it.

Each row also carries **`logics`** — the named rules applied to that call and
what each one scored, which is the structured answer to "why this number". Two
cases are planted there too: `seed-adjacent` fires with **no score of its own**
(a flag, not a zero — it stays null and is drawn as *fired*), and
`high-traffic-originator` fires on most of the forest, which is what a rule
describing the dataset rather than the case looks like. One call's details show
the breakdown; the Analysis view is where the second one becomes obvious.

## The identity cards

`identities.json` is one card per phone number, for the numbers in
`sample-records.json`, in the shape `config/identity.json` declares:

```json
{ "results": [ { "number": "+15550000001", "display_name": "Alice Carter" } ] }
```

The photos here are generated SVG initials carried as `data:` URIs — which is
the point rather than a shortcut. The HTML output makes no external requests,
so a picture is written into the page or is not shown; a service that sends an
`http(s)` URL instead has it fetched and inlined at build time
(`inline_photos`).

Five cases are planted, and the fifth is the one to read the file for:

- **full card**, **no photo**, **bare card** (a number and nothing else),
  **no card at all** (`+15550000009` is simply absent — the views then show the
  number exactly as they always did), and
- **`unit` and `handset`**, which nothing in `config/identity.example.json`
  names and which appear on the card anyway, as labelled fields in arrival
  order. That is the promise the file exists to demonstrate: adding a field to
  what your directory returns needs no change to the config, the fetcher or the
  viewer.

## The transcripts

`transcripts.json` is what was said on every sample call a forest can reach, in
the shape `config/transcripts.json` declares:

```json
{ "results": [ { "call_id": "d0-c4", "segments": [
  { "start": 0.0, "end": 3.4, "speaker": "A", "text": "..." } ] } ] }
```

**Times are offsets from the start of the call, in seconds** — not epochs. An
engine that answers in milliseconds sets `time_scale` to `0.001` and changes
nothing else. **Speakers are the engine's labels**, and nothing maps them onto
the call's caller and receiver: a mapping the engine did not make is a guess.

Four cases: segmented turns (the normal one), whole text with no segments at
all (a service that cannot diarise is not a broken one — it becomes a single
segment), an RTL transcript in a page that may be in English, and **fetched on
demand**.

That last one is what `max_calls` is for, and it is worth being exact about,
because the obvious way to stage it is wrong. A build sweeps only its first
`max_calls` calls — `5` in the demo config, against `200` in the example — so
most calls open with a **Fetch transcript** button, and pressing it asks this
same service for that one id via `GET /api/builds/{id}/transcript/{call_id}`.
It answers, because every reachable call is in here.

Staging it the other way — leaving calls *out* of this file so the sweep misses
them — looks equivalent and is not: the on-demand fetch reads the same file, so
the button could never succeed for exactly the calls that offer it. **A call
the sweep skipped is a call nobody has asked for yet, not one nobody
transcribed.** To see the genuinely-absent case, delete an entry: the service
then answers with nothing for that call, which is a different thing and says
so.

The only calls with no entry are `d8-dec-bad-timestamp`,
`d8-dec-end-before-start` and `d8-dec-missing-field` — the three records that
fail to parse, so they never reach a forest and no reader can open them.

### The same speech, the other way round

`transcripts-two-field.json` is the same conversations in the shape a lot of
telephony vendors answer in: **one field per side of the call**, each holding
that side's turns with a marker where the other side takes over.

```json
{ "results": [ { "call_id": "d0-c4",
  "a_text": "are you at the depot #stop# then take the rank",
  "b_text": "the gate is shut #stop# on my way" } ] }
```

Read alternately, A first — `a[0]`, `b[0]`, `a[1]`, `b[1]` … To run against it,
point `config/transcripts.json` at this file and add to its `response`:

```json
"a_text_key": "a_text", "b_text_key": "b_text", "turn_separator": "#stop#"
```

The separator is configuration, never assumed: a marker guessed wrong glues two
people into one turn and says nothing about it. **An empty piece is a turn that
side sat out, and it holds its place** — both fields are split first and paired
by index, because dropping empties as you walk gives a transcript that reads
perfectly with every later line in the wrong mouth.

Two things this shape cannot carry, and does not pretend to. There are **no
times** — an offset invented by dividing the call up evenly would look exactly
like one the engine measured. And speakers here are **channels**: `d5-ov1`,
where the handset is passed to a third person mid-call, comes back with that
voice on side B, which is what a two-channel recording of that call would
actually hold.
