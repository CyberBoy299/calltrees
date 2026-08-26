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
| speech | `transcripts-rows.json` | the same answer, a table of turns with times | see below |
| speech | `transcripts-languages.json` | the same calls twice, one array per language | see below |

All three answer files are wired the same way, and it is worth understanding
once: `config/<feature>.json` points `url` at the file with an **absolute**
`file:` URL. No file mode was added to do that — `urllib` reads a `file:` URL
and ignores the body it would have POSTed, so the client, the fold and the
views all run exactly as they do over HTTP, and only the source of the bytes
differs. Every batch reads the whole file and keeps the ids it asked about, so
it stays correct at any `batch_size`.

## The provider

`sample-records.json` — 74 records, one scenario per calendar day so no case
bleeds into another. Already wired as `local-sample` in
`config/providers.json`; the same entry appears in `providers.example.json`.

**Day 0 also holds the cases the default UI parameters build**, because that is
the search somebody runs first and it should show what the tool does:

- **a run of three** (`d0-rep-a/b/c`, Iris Bauer → Farah Haddad) and **a run of
  two** (`d0-pair-a/b`, Jonas Weber → George Miller). Consecutive calls between
  the same pair, which the graph draws as one arrow with a ×N badge and the
  details panel takes apart into a tab per call. Their scores are deliberately
  far apart — 12.5, 88.2 and one the service had no opinion about — so the
  arrow's colour (the highest, 88.2) is visibly not the tree's number (a mean,
  around 42), and the unscored tab reads as unscored rather than as zero.
- **a twenty-minute call** (`d0-long`, Karim Aziz → Alice Carter), which is
  what `maximal_call_length` is for: set it to 600 and this is the one call
  that goes. It is a root with no branch of its own, so removing it changes the
  forest's shape and nothing else.

Karim Aziz has **no identity card**, so the views fall back to the
identification the CDR itself carries — the middle step of the three-step name
preference, in the same tree as parties who do have cards.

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

Both derived files are **generated**, not maintained: run
`python tools/transcript_shapes.py` after editing `transcripts.json` and they
are rewritten from it, so the words stay identical across all three and only
the encoding differs.

### The same speech again, as a table of turns

`transcripts-rows.json` is the third shape, and the one a service that answers
out of a database tends to send: **a row per turn** rather than a row per call.
The call id repeats down the table, and each row holds one thing each side said
with the seconds after the call started that they said it.

```json
{ "results": [
  { "ID": "d0-c4", "A_speaker_text": "are you at the depot", "A_time": 0.0,
                   "B_speaker_text": "the gate is shut",     "B_time": 4.6 },
  { "ID": "d0-c4", "A_speaker_text": "then take the rank",   "A_time": 10.2,
                   "B_speaker_text": "on my way",            "B_time": 17.0 } ] }
```

To run against it, point `config/transcripts.json` at this file and set in its
`response`:

```json
"id_key": "ID",
"a_text_key": "A_speaker_text", "b_text_key": "B_speaker_text",
"a_time_key": "A_time",         "b_time_key": "B_time"
```

**Rows sharing an id are one call**, read in the order they arrived. There is no
switch for that and no third code path: it is the two-field shape one line at a
time, and a field holding a single turn simply splits into one piece. What it
replaced was a real hazard — keying rows straight into a dictionary by call id
would have kept the *last* row of each conversation and dropped the rest without
a word.

Unlike `transcripts-two-field.json`, **this shape does carry times**, because
the table has a column for them; drop the two `*_time_key` lines and the turns
arrive with none, which the viewer draws as no time rather than as `0:00`.

### The same calls in two languages, from one request

`transcripts-languages.json` is what a service that transcribes *and*
translates returns: the same calls twice in one answer, under an array per
language, identically shaped.

```json
{ "results_en": [ { "call_id": "d0-c7", "segments": [ ... ] } ],
  "results_he": [ { "call_id": "d0-c7", "segments": [ ... ] } ] }
```

To run against it, point `config/transcripts.json` at this file and put in its
`response`:

```json
"languages": [
  { "list_key": "results_en", "language": "en", "label": "English" },
  { "list_key": "results_he", "language": "he", "label": "עברית" } ]
```

The **request does not change** and neither does any other key: only where each
array is, and what language it holds. The first entry is the primary language —
what a reader sees before choosing — and the rest ride along with it as
`alternates`, which is what the switch in a call's details moves between. A
language missing from an answer costs that language and nothing else.

**The second language is not a translation.** Every line is the English one
with `[he]` in front of it, because this file is generated and nothing here can
translate. What it exercises is the *shape* — two arrays, one request, a switch
that changes which is on screen — and the marker is how you see at a glance
that the switch worked. Do not read the words as an example of what a
translation looks like.
Within one row the two times decide who spoke first; across rows the order is
the service's own and is never re-sorted. The calls `transcripts.json` returns
as whole undivided text are one row here with no time columns at all.

The language, engine and confidence sit on the **first row of each call only** —
one call has one of each however many rows carried it.
