# Changelog

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning follows [SemVer](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **A transcript can arrive as one field per side of the call.** The shape a
  lot of telephony vendors answer in, and the one shape the client could not
  read: no timed segments, but the two channels were never mixed, so each
  side's speech comes back whole with a marker where the other side takes
  over. Name the two fields (`response.a_text_key` / `b_text_key`) and they are
  read alternately — A first — back into ordinary segments, so every view, the
  search and the on-demand fetch treat them like any other transcript.

  **The marker is configuration** (`response.turn_separator`, `"#stop#"` by
  default) and is never assumed: guessed wrong it glues two people into one
  turn and says nothing about it, so an empty one is refused at load rather
  than silently producing a two-line transcript of an eight-turn call.

  Both sides are split first and paired **by index**. Walking the two fields
  and dropping empty pieces as you go is the obvious implementation and is
  wrong: a side that says nothing on its turn leaves an empty piece, and
  dropping it shifts every later line onto the other speaker — a transcript
  that reads perfectly and attributes all of it to the wrong person. Uneven
  fields need no rule of their own; whoever has more pieces keeps speaking,
  which is what the last word in a call looks like.

  The shape carries **no times**, and none are invented: an offset made by
  dividing the call up evenly would look exactly like one the engine measured.
  A service that sends segments *and* these fields is read from its segments.
  Off while both keys are `""`, so no existing config changes meaning.
  `mocks/transcripts-two-field.json` is the whole sample corpus re-encoded in
  it, word for word.

### Added
- **An Analysis view.** The other five views answer "what happened"; this one
  answers "which part of it should I open first". Busiest numbers, split by
  which side of the call they were on; when the calls happened across the
  range; how closely calls followed one another (the gap the linking rule
  actually tests, with the overlap side marked); how long they were; and every
  tree ranked in a table you can click to focus. Six headline figures above
  them — distinct pairs, median call, busiest hour, repeat pairs, and the share
  of calls scored and transcribed.

  The filter box is a **lens** on this tab rather than a highlighter: the
  numbers are computed from the calls it leaves, so typing in it re-renders
  the charts. Every chart follows the same small set of rules — one hue unless
  the series *are* the subject, thin marks with air in every slot, a 2px
  surface gap as the separator rather than a stroke, the extreme labelled and
  the rest in the hover, and text that never wears the data's colour. Exactly
  one chart has two colours, because exactly one has two series; both are
  documented categorical slots, validated in light and dark.

- **A package id, injected into the scoring request.** A build can now carry
  `package_id`, and `{{package_id}}` is substituted wherever
  `config/scoring.json` writes it — in the url, in a header, or anywhere in a
  body template — so a scoring service that scopes its answers by case, batch
  or dataset can be told which one. In the url it is percent-encoded, so an id
  containing a slash stays one path segment instead of quietly becoming two.

  Using the placeholder makes the field **required**: a build without one is
  refused with a sentence in its progress rather than a real service being
  asked about a package literally named `{{package_id}}`. Services that have no
  notion of a package never see the field.

- **Zoom on the graph.** "Enlarge" fills the screen with whichever view is
  showing; this is the other axis of the same problem — a forty-number subgraph
  is unreadable at 100% and a two-number one is unreadable at 60%. In, out, and
  **Fit**, which scales the whole forest to the panel; ctrl/⌘-scroll does it
  too. It scales the *drawing*, not the container, so dragging a number stays
  exact at every level.

### Added
- **Logics: the named rules applied to a call, and what each one scored.** A
  score is one number and nobody can argue with it. `response.logics_key` names
  the list each row carries, and a call's details then show the breakdown
  behind its number — each rule with its own score, on the same scale as the
  call's, plus whatever else the rule sent (a threshold, the value it observed,
  a rule version) as labelled fields underneath. That is the part a reader can
  disagree with, which is what makes it worth more than the number.

  Three properties, each of which would be a bug the other way round: a logic
  with **no score of its own is a flag, not a zero** — it says *fired* rather
  than drawing an empty bar, because an empty bar reads as a judgement nobody
  made; logics are kept for calls the service returned **no overall score**
  for, because a rule that fired is a fact about the call either way; and three
  input shapes are accepted (rows, a bare name→score object, bare names) with
  the common spellings tried after the configured keys, so most services need
  no reshaping.

  They appear twice on purpose. In a call's details, the breakdown. In
  **Analysis**, every logic ranked across the calls on screen with how often it
  fired and its average — the only way to see that a rule fires on nearly
  everything and is describing the dataset rather than the case. Clicking one
  narrows the whole view to the calls it fired on, and the filter box searches
  logic names.

- **A Cards view: the same graph, at a size that shows a person.** The graph
  answers "how did the calls run"; at 176px a node can only be a dot, a short
  name and a number. This is the same layout, same edges, same dragging and
  zooming, with every number drawn as its identity card instead — the face big
  enough to recognise, the name at a size nobody leans in for, the role under
  it, the tags, and how much that party talked. A number no directory knew
  still gets a ticket, with its initials on the disc; that it has less on it
  than the one beside it is itself worth seeing.

- **A transcript mock you can actually read.** `mocks/transcripts.json` was
  five short samples; it is now 35 transcripts and 164 turns, with six of the
  ten scenario days carrying a story across their calls — the depot gate
  jamming while a fare waits, a shift handover with no rota, a bag walking six
  hops up the chain, a ten-minute argument where a third person is handed the
  phone mid-call. The right people are on the right calls at offsets inside
  each call's real duration, so opening one call after another reads as a
  sequence rather than as disconnected samples. (It has since been completed to
  all 66 reachable calls — see **Fixed** below.)

### Fixed
- **"Fetch transcript" now has something to fetch.** In the demo the button
  failed for every call that offered it, with `no transcript for call '...'`.
  The mock held transcripts for 35 of the 68 sample calls and the missing ones
  were described as exercising the on-demand path — but on-demand reads *the
  same file*, so the button could only ever fail for exactly the calls that
  showed it. Every call a forest can reach now has an answer (the three
  records that fail to parse do not, since they never reach one), and the
  demo's `max_calls` is what leaves calls for the button instead: the sweep
  stops at 5 and the rest are fetched on demand, successfully.

  **A call the sweep skipped is a call nobody has asked for yet, not one
  nobody transcribed.** Staging the second by withholding the first made the
  two indistinguishable from the reader's chair.

### Changed
- **The transcript moved into the call's details, and the Speech tab is gone.**
  A transcript is only ever *about* one call, so a tab of them asked you to
  pick the call a second time to read what a click had already selected. Open a
  call and the words are there, drawn as the conversation they were: bubbles,
  one side per speaker, the offset into the call tucked under each turn.

  What the layout borrows is the shape, never the claim. The two sides are the
  **engine's** speaker labels, each run of turns is tagged with the label it
  belongs to, and nothing maps a diarisation id onto the caller or the
  receiver — a guess about who said what is the worst kind to make quietly. The
  **Fetch transcript** button for a call the build's capped sweep did not cover
  is in the same place, beside where its words will appear.

- **A tree's score is now the average of its calls, not the highest.** A tree
  is a body of evidence and its number should describe the body rather than its
  loudest member. `max` is still there in `aggregate` for when a score is a
  *flag* rather than a character — one notable call then cannot be diluted by
  the ordinary ones around it — along with `sum`. The choice is a real one:
  `mean` ranks a small hot tree below a large warm one and `max` does the
  opposite, which is why the coverage (`from 3 of 40`) sits beside the number
  either way. Graph edges fold their bundled calls the same way, so an edge
  never tells a different story from the trees around it.

- **One palette across the iframe seam.** The app shell and the viewer inside
  it were drawing from two different palettes — blue-grey `#f6f7f9` / `#ffffff`
  / `#2f6feb` outside, warm off-white `#f9f9f7` / `#fcfcfb` / `#2a78d6` inside
  — with a font-size step at the boundary for good measure. Side by side that
  reads as two products glued together, and no amount of spacing fixes it. The
  shell now takes the same documented values, value for value, so the seam has
  nothing left to show. Along the way: focus rings that ring rather than
  outline, controls on one radius scale, the package id nested inside the
  scoring switch it belongs to, and the result frame painted the page's own
  colour instead of white (which flashed on every load in dark mode).

### Added (previously)
- **A build you can watch, instead of one you wait for.** The forest is
  published after every expansion step, and the app draws it as it grows — the
  first layer appears as soon as it exists, and the rest arrive on top of it.
  A build against a rate-limited provider used to be minutes of a progress log
  followed by everything at once, which reads as a hang.

  `build_trees(..., on_layer=...)` hands the caller the forest as it stands,
  grouped and marked as if the build had stopped there, so what a view draws is
  a *real* forest — just not the final one. It says so: the payload carries
  `partial: true` and the page shows a standing banner, because a half-built
  tree must never be read as a finding. `GET /builds/{id}/result?live=true`
  serves it (html and json only; a CSV of half a forest looks like a whole
  one), and `partial_seq` on the job view tells "new layer" from "polled
  again".

  The part that matters most is how it grows in the browser. The page is
  loaded **once** and every later layer is pushed into it as data, so a landing
  layer no longer costs you the tab you were on, the numbers you had dragged,
  the call you had selected, the filter you had typed or where you had
  scrolled to — which is exactly what you lose to a reload, at exactly the
  moment you are paying attention. Publishing cannot change the build: a
  watched build and an unwatched one produce byte-identical results, pinned by
  a test.

- **Re-run on the calls a build already fetched.** `{"from_build": "<job id>"}`
  is a fourth way to supply calls, beside a provider, an ad-hoc source and
  inline records. Most of what happens after a build is not a new question —
  a wider window, a shape filter, the other direction, scores this time — and
  every one of those used to mean fetching the same rows from the provider
  again. Now it costs **no provider traffic** and lands in milliseconds.

  It is a `SourceStrategy` and nothing else: the calls become a
  `LocalCallSource` and the same builder runs the same pipeline, so there is no
  second path to keep correct. What it cannot do, it says plainly — only the
  calls that build *kept* are there, so widening the range or raising
  `max_layers` finds **less**, not more, and a genuinely new question is still a
  new build. The UI offers it as a second, quieter button under Run, once there
  is a build to run it on.

- **A colour for scoring that failed, apart from scoring that had no
  opinion.** A call with no number against it was grey either way, which
  quietly turned an outage into a finding. There are now three states:
  *scored*, *unscored* (the service answered and had nothing to say) and
  *error* (the request carrying that call failed, so nobody has judged it).
  The client names the ids in a failed batch, the fold marks the trees they
  belong to, and the views paint them in their own colour — off the
  blue→amber→red ramp on purpose, so it cannot be misread as a position on the
  scale. Both colours are configuration (`colors` in `scoring.json`, validated
  as hex), because what a deployment reads as "we could not tell you" is a
  decision about its palette. The legend names them; the build's progress says
  how many trees were affected.

- **Why a tree scored what it did.** Selecting a tree shows the fold in
  words — "88 is the highest of the 12 scored calls in this tree, of 40" — and
  then the calls it was folded from, highest first and clickable, so "why is
  this at the top" takes you to the call that put it there. That half is
  always available, because the fold is arithmetic this tool performed.

  The other half is whatever the scoring service says: name
  `response.reasons_key` and each row's reasons travel through to the panel,
  marked as the service's words rather than ours. Nothing interprets them — a
  sentence, a list of sentences, an object of label→value, or rows of
  `{label, value, weight, detail}` all arrive intact, because what counts as a
  reason belongs to whatever computed one.

- **Identity cards: a face and a name instead of eleven digits.** A new
  optional service (`config/identity.json`) is asked who each number belongs
  to and answers with a **card** — a picture, a display name, a line of
  context, tags, and however many labelled fields it wants to send. The card's
  name is then used as the party's name in *every* view, and the whole card is
  laid out in the details panel.

  **Every key the service sends shows up.** Only the keys named in the config
  get a place of their own; every other key becomes a labelled field, in the
  order it arrived — so adding a field to what a directory returns needs no
  change to the config, the fetcher or the viewer. **Pictures are carried, not
  linked**: the HTML output makes no external requests, so a remote photo URL
  is fetched once at build time and written into the page as a `data:` URI,
  capped by `max_photo_bytes`. A photo that is too big, unreachable or not an
  image is simply left off — it is a picture, and no picture is worth failing a
  build for.

  Split like the scores: `engine/identity.py` is pure and `identity/` is the
  service package. Three switches, `GET /api/health` reports
  `features.identities`, and a failed lookup costs the faces, not the trees.

- **A Speech tab: what was said, beside who said it to whom.** A second new
  optional service (`config/transcripts.json`) returns per-call segments — a
  stretch of speech, when it happened, and who was speaking — laid out as the
  conversation it was. Segment times are **offsets from the start of the call,
  in seconds** (`time_scale` handles an engine that answers in milliseconds),
  because that is what engines emit and the only form that survives a CDR clock
  disagreeing with the audio's. Speaker labels are the **engine's**, coloured
  consistently and never mapped onto the call's two parties: a mapping the
  engine did not make is a guess, and a guess about who said what is the worst
  kind to make quietly.

  Transcripts also **load on demand**. A build's sweep is capped, because
  transcribing a 400-call forest up front is a long wait for text nobody has
  opened; a reader who opens a call the sweep missed gets it from
  `GET /builds/{id}/transcript/{call_id}`, which ignores the cap — the call
  somebody asked for is never the one that gets dropped. In the app the page
  asks its host and the host asks the API; the downloaded file carries what it
  was built with and stays a file that works offline. The filter box searches
  transcript text too, so a call can be found by something said on it.

- **A details panel that stays put.** Everything the tooltips say, pinned:
  click a call, a number or a tree caption and it stays until you pick
  something else. A tooltip is right for a glance and cannot be read from,
  compared or copied out of, and it vanishes at the moment you decide you want
  a second look. The panel carries what a tooltip has no room for at all — the
  identity card behind a number, the arithmetic behind a score, the first turns
  of a transcript — and every cross-reference in it is a link: a contributing
  call, the tree a call sits in, the transcript in full.

- **A way to actually test the viewer.** `node --check` proved the largest file
  in the repo parses and nothing whatever about a click.
  `tools/viewer_smoke.mjs` loads it into jsdom with payloads the library itself
  built (`tools/viewer_payloads.py`) and then *uses* it — every view, a
  selection of each kind, folding, focusing, the depth control, the filter, the
  details toggle, and a payload replaced mid-build, in both languages and once
  with none of the optional data. Not in CI, since it needs `npm install` in
  `frontend/`; the commands are in `CLAUDE.md`.

- **Folding and focusing trees.** A forest of forty trees in one scroll is
  unreadable however good each tree is. A tree's caption is now three controls:
  fold it away, select it, or **focus** it — one tree on its own, in every
  view, so switching tabs keeps you on what you were looking at. A depth
  control opens every tree down to a chosen layer and folds the rest, and
  "Collapse all" now folds the trees themselves rather than leaving forty
  captions and forty root rows.

- **Tree scores, off by default.** A build can ask an external scoring service
  for a score per call, which is folded into one score per tree; the HTML view
  then **ranks the trees highest first and colours each one** on a fixed
  gradient, so the tree worth opening is the one at the top in the hottest
  colour. Every view agrees on the order — switching tabs never reshuffles the
  page — and the table gains a per-call score column, the numbers the tree
  scores are folded from.

  Split like the layer summaries: `engine/scores.py` is pure (plan the ids,
  fold the answers, stdlib only) and `scoring/` is a service package holding
  the config and an HTTP client. The engine never imports `scoring/`, and this
  one brings **no new dependency at all** — it speaks plain JSON over `urllib`,
  like the CDR sources.

  Two properties of the data shape the whole design. **A call id is not a
  position**: seeds are analysed independently, so the same call legitimately
  sits under two of them, and one returned score has to reach every tree it
  belongs to. **The service answers about call ids, not about our request**: a
  shared endpoint may answer about ids from someone else's query and may omit
  ids we asked for. Ids we did not ask about are dropped rather than trusted —
  a stray score would silently move a tree's number — and both counts are
  reported in the build's progress. Nothing depends on the order of the
  response, so a service that returns its results shuffled, deduplicated or
  short is handled identically.

  **A tree no call of which came back scored is unscored, which is not zero.**
  It sorts after every scored tree and is drawn in neutral grey rather than at
  the cold end of the gradient, because "nobody judged this" and "judged, and
  dull" are different facts. Where the service scored only part of a tree the
  badge says so (`from 3 of 40`), since a number folded from a twelfth of a
  tree deserves to be read as one.

  The gradient's ends are the **configured** scale, never the build's own
  range: a colour meaning "worst in this build" would mean something else in
  the next one, and the point of colouring by score is that the same colour
  means the same thing every time.

  Three switches, outermost first: no `config/scoring.json` (or
  `"enabled": false`) → off for the deployment; `"score": false` on the request
  (the default) → off for that build; no scores in the result → the views
  render no colour and change no ordering. `GET /api/health` reports
  `features.scores` so the UI hides the checkbox rather than offering one that
  would do nothing. **A failed scoring run never fails a build** — the forest
  is the product and the score is a judgement on it, so an unreachable endpoint
  costs the colours, not the trees. Copy `config/scoring.example.json`; the key
  names of both the request and the response are configuration, the same way
  `providers.json` pairs each CDR service with its own `FieldMap`.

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

### Fixed
- **The tooltip works in enlarged mode.** Hovering a call while enlarged showed
  nothing, in both of the ways the viewer can enlarge and for two unrelated
  reasons: native fullscreen paints only the fullscreen element's subtree, and
  the tooltip lived on `<body>` as a sibling of it, so it was never drawn; the
  overlay fallback sits at `z-index:100` against the tooltip's `50`, so it
  covered it. `setBig()` now parents the tooltip into the viewer root while
  enlarged and returns it to `<body>` on the way out, which fixes both at once.
  `position:fixed` still measures against the viewport, because nothing between
  sets a transform, filter or perspective.

  Worth knowing for anyone testing this: the element was styled `opacity:1`
  throughout the bug — it was rendered nowhere, not hidden. An assertion on
  opacity passes either way, so this is pinned by screenshotting an enlarged
  hover, not by reading a style.

### Changed
- **One reader for the optional config files, and one JSON POST.** Four
  features are now configured by a file of their own — summaries, scores,
  identity cards, transcripts — and all four want the same five things from it:
  a missing file means off, `${ENV_VAR}` is substituted, `_comment` keys are
  stripped at every depth, an unknown key is a typo and is reported, and a
  broken file costs its feature and nothing else. That was four copies of the
  same code; it is now `configfile.py`, and the registry stays out of it
  because it is not optional and its failure *is* fatal. Likewise `httpjson.py`
  holds the one JSON POST all three HTTP-speaking service packages make,
  including the care around a failure — the response body of a rejected request
  is where the service says why, so it belongs in the message a user sees.

- **Routes are painted by score, not just labelled with it.** A graph edge *is*
  a call, so it is drawn in that call's colour and drawn heavier — on a dark
  canvas a hue change alone reads as a rendering artefact, while a thick hot
  line reads as a route. An edge standing for several calls between one pair
  folds them the same way a tree folds its own, so under the default `max` a
  single hot call paints the whole route hot rather than being averaged out of
  sight behind a bundle badge. Unscored routes are dashed rather than coloured.

  The indented view gains a rail down the leading edge of every row plus a wash
  behind it, and the timeline's bars take the score colour in place of the
  layer ramp, so a block of hot calls is legible as a block instead of as a
  column of numbers to be read one at a time. The tree's own score is stated
  once and loudly at the head of the tree.

  Score colours are set through CSS custom properties rather than inline
  `stroke`/`background`, so the existing highlight rules still override them:
  what the reader clicked stays the loudest thing on screen.

- **Parsing a fetch is about 3× faster**, which is most of a build's CPU. With
  the network taken out, parsing was ~97% of engine time (9.9s for 200k rows,
  against 0.2ms to build the trees from them), and two constants were being
  recomputed per row inside it. `FieldMap.required()` re-normalised its four
  field specs on every call and was called twice per record — eight tuple
  rebuilds per row of a mapping that cannot change, since `FieldMap` is frozen
  — so it is now built once in `__post_init__`. `normalize_number` ran a
  per-character generator over numbers that were already bare digits or E.164,
  so the already-normalised case now costs one `isdigit()` on the whole string.
  Measured on 50k rows: 2494ms → 842ms (epoch), 2712ms → 1085ms (ISO); 200k
  rows: 9.9s → 3.4s. No behaviour change, and the fast path is pinned against
  the old implementation for every spelling it can be given.

- **The linking window is entered in minutes.** Nobody thinks about the gap
  between two calls in seconds — "20 minutes" is the sentence an analyst says
  and "1200" is arithmetic they had to do first. The form field is
  `time_difference_between_calls_minutes` and carries its unit in its name,
  because the API's field of the almost-same name is in seconds and a silent
  unit change under an identical name is a trap. The conversion happens in one
  place (`toApiParams`); the wire, the engine and every `providers.json` are in
  seconds exactly as before. The default moved from 1000 seconds (16m40s, a
  number that only looked deliberate) to **15 minutes**.

- **A fetch that comes back entirely on the wrong side of the call now says
  so.** `RemoteCallSource` files each returned row under the party the lookup
  asked about and discards the rest; a provider whose `role` vocabulary does
  not mean what the source thinks it means therefore returned data, had all of
  it dropped, and produced an empty forest with nothing to go on. This is the
  signature of an up-tree that "never works" while down-trees are fine — up
  asks for the calls a number *received*, and a provider answering with the
  ones it *placed* satisfies neither the filter nor the reader.

  Rows discarded for being about a number we *did* ask about, on the other
  side, are now counted (`SourceStats.records_wrong_side`) and, when a fetch
  yields **nothing usable at all**, reported in the build progress with the
  knob that fixes it named. Deliberately silent when the lookup still returned
  something: a provider that ignores `role` and answers with both sides is
  working, and warning there would train the reader to ignore the warning that
  matters.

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
