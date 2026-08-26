"""Re-encode mocks/transcripts.json into the other shapes a service sends.

One corpus, four encodings. `mocks/transcripts.json` is the source of truth --
timed segments with a speaker on each -- and the other two files are derived
from it, so the words are identical everywhere and only the shape differs. That
is the point of having them: a reader comparing the three is looking at one
conversation described three ways, not three sets of test data.

    PYTHONPATH=src python tools/transcript_shapes.py

Written because keeping them in step by hand does not survive the first edit to
the corpus. Add a call to transcripts.json and run this; both derived files are
rewritten from it.

  transcripts-two-field.json   one field per side, turns cut by a marker. No
                               times: this shape cannot carry them, and an
                               offset invented by dividing the call up evenly
                               would look exactly like one somebody measured.
  transcripts-rows.json        a table of turns -- the call id repeating down
                               it, one thing each side said per row, and a
                               time column per side.
  transcripts-languages.json   one answer holding the same calls twice, under
                               a key per language. The second language is
                               MARKED, NOT TRANSLATED -- see its own comment.

Speakers become CHANNELS in both: the corpus has a call where the handset is
passed to a third person mid-call, and in a two-channel recording that voice
would have been on side B with whoever was holding the phone. Anything that is
not "A" is folded onto B.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

MOCKS = Path(__file__).resolve().parent.parent / "mocks"
SOURCE = MOCKS / "transcripts.json"
SEPARATOR = "#stop#"

TWO_FIELD_COMMENT = [
    "The same speech as transcripts.json, in the OTHER shape a speech",
    "service commonly answers in: one field per side of the call, each",
    "holding that side's turns with a marker where the other side takes",
    "over. Generated from transcripts.json by tools/transcript_shapes.py,",
    "so the words are identical and only the encoding differs -- which is",
    "the point of having it.",
    "",
    '  { "results": [ { "call_id": "d0-c4",',
    '      "a_text": "first thing A said #stop# second thing A said",',
    '      "b_text": "what B said in between #stop# and after" } ] }',
    "",
    "Read alternately, A first: a[0], b[0], a[1], b[1] ... An empty piece",
    "is a turn that side sat out, and it holds its place rather than",
    "being dropped -- drop it and every later line lands in the wrong",
    "mouth.",
    "",
    "To run against this instead, point config/transcripts.json at this",
    'file and add to its "response":',
    "",
    '  "a_text_key": "a_text", "b_text_key": "b_text",',
    '  "turn_separator": "#stop#"',
    "",
    "THERE ARE NO TIMES IN THIS SHAPE. transcripts.json keeps them; this",
    "one cannot carry them, and nothing invents them.",
    "",
    "SPEAKERS ARE CHANNELS HERE, not people. Where transcripts.json has a",
    "third voice -- d5-ov1, the handset passed to somebody else mid-call",
    "-- that voice shares side B, because a two-channel recording of that",
    "call is what it would actually have been on.",
]

ROWS_COMMENT = [
    "The same speech as transcripts.json, in the shape a service answers with",
    "when it sends a TABLE OF TURNS rather than a row per call: the call id",
    "repeats down the table, and each row holds one thing each side said with",
    "the seconds after the call started that they said it.",
    "",
    '  { "results": [',
    '      { "ID": "d0-c7", "A_speaker_text": "...", "A_time": 0.0,',
    '                        "B_speaker_text": "...", "B_time": 4.6 },',
    '      { "ID": "d0-c7", "A_speaker_text": "...", "A_time": 10.2, ... } ] }',
    "",
    "Rows sharing an id are ONE call, read in the order they arrived. There is",
    "no switch for that -- it is the two-channel shape one line at a time, and",
    "a field holding a single turn simply splits into one piece.",
    "",
    "To run against this instead, point config/transcripts.json at this file",
    'and set in its "response":',
    "",
    '  "id_key": "ID",',
    '  "a_text_key": "A_speaker_text", "b_text_key": "B_speaker_text",',
    '  "a_time_key": "A_time",         "b_time_key": "B_time"',
    "",
    "UNLIKE transcripts-two-field.json, THIS SHAPE CARRIES TIMES, because the",
    "table has a column for them. Drop the two *_time_key lines and the turns",
    "arrive with no times at all -- which the viewer draws as no time, never",
    "as 0:00.",
    "",
    "The language, engine and confidence sit on the FIRST row of each call",
    "only -- one call has one of each however many rows carried it.",
    "",
    "The calls transcripts.json returns as whole undivided text are one row",
    "here with no time columns at all, which is the same call and the same",
    "absence of a measurement.",
    "",
    "Generated from transcripts.json by tools/transcript_shapes.py, so the",
    "words are identical and only the encoding differs. Speakers are CHANNELS",
    "here: where transcripts.json has a third voice (d5-ov1, the handset",
    "passed to somebody else mid-call) that voice shares side B, because that",
    "is what a two-channel recording of the call would have been.",
]


LANGUAGES_COMMENT = [
    "The same calls TWICE IN ONE ANSWER, under a key per language -- what a",
    "service that transcribes and also translates returns for one request.",
    "The two arrays are shaped identically; only the key differs, which is why",
    "config names a list_key per language and nothing else changes:",
    "",
    '  { "results_en": [ { "call_id": "d0-c7", "segments": [...] } ],',
    '    "results_he": [ { "call_id": "d0-c7", "segments": [...] } ] }',
    "",
    "To run against this instead, point config/transcripts.json at this file",
    'and put in its "response":',
    "",
    '  "languages": [',
    '    { "list_key": "results_en", "language": "en", "label": "English" },',
    '    { "list_key": "results_he", "language": "he", "label": "עברית" } ]',
    "",
    "The first language listed is the primary one; the rest ride along as its",
    "alternates and the viewer offers a switch between them.",
    "",
    "THE SECOND LANGUAGE IS NOT A TRANSLATION. Every line is the English one",
    "with a marker in front of it, because this file is generated and nothing",
    "here can translate. What it exercises is the SHAPE -- two arrays, one",
    "request, a switch that changes which is on screen -- and marking the",
    "lines is the only way to see at a glance that the switch worked. Do not",
    "read the words as an example of what a translation looks like.",
]

MARK = "[he]"


def marked(calls: list[dict]) -> list[dict]:
    """The corpus again, every line marked -- a stand-in, never a translation."""
    out = []
    for call in calls:
        copy = dict(call)
        copy["language"] = "he"
        if call.get("segments"):
            copy["segments"] = [
                {**segment, "text": f"{MARK} {segment.get('text', '')}".strip()}
                for segment in call["segments"]
            ]
        if call.get("text"):
            copy["text"] = f"{MARK} {call['text']}".strip()
        out.append(copy)
    return out


def _sides(call: dict[str, Any]) -> tuple[list[dict | None], list[dict | None]]:
    """One call's segments split onto the two channels, in aligned slots.

    Anything the engine did not label "A" goes to B -- see the module
    docstring. What matters here is not just which side said what but that the
    two lists PAIR BY INDEX back into the order it was actually said in, since
    that is how both derived shapes are read: a[0], b[0], a[1], b[1] ...

    Splitting the segments into two lists and lining them up is therefore not
    enough. When one side speaks twice in a row -- which the corpus does, where
    the handset is passed to a third person mid-call and that voice lands on
    side B right after B -- the naive split slides every later turn one slot
    up the other side, and the transcript reads perfectly with lines in the
    wrong mouth from there on.

    So a side that sat a turn out gets an empty slot (None) holding its place.
    The readers drop the empties; the alignment is what survives.
    """
    a: list[dict | None] = []
    b: list[dict | None] = []
    for segment in call.get("segments") or []:
        if segment.get("speaker") == "A":
            if len(a) > len(b):
                b.append(None)      # B said nothing that round
            a.append(segment)
        else:
            if len(b) >= len(a):
                a.append(None)      # A said nothing that round
            b.append(segment)
    return a, b


def two_field(calls: list[dict]) -> list[dict]:
    rows = []
    for call in calls:
        row: dict[str, Any] = {"call_id": call["call_id"]}
        for key in ("language", "engine", "confidence"):
            if call.get(key) not in (None, ""):
                row[key] = call[key]
        if call.get("segments"):
            a, b = _sides(call)
            joiner = f" {SEPARATOR} "
            # An empty slot is written as an empty piece rather than skipped:
            # it is what holds the two sides in step.
            row["a_text"] = joiner.join("" if s is None else s["text"] for s in a)
            row["b_text"] = joiner.join("" if s is None else s["text"] for s in b)
        else:
            # Whole undivided text: one side said all of it, as far as this
            # shape can tell, and there is nothing to cut on.
            row["a_text"] = call.get("text", "")
            row["b_text"] = ""
        rows.append(row)
    return rows


def turn_rows(calls: list[dict]) -> list[dict]:
    rows = []
    for call in calls:
        if not call.get("segments"):
            rows.append({"ID": call["call_id"],
                         "A_speaker_text": call.get("text", "")})
            continue
        a, b = _sides(call)
        for index in range(max(len(a), len(b))):
            row: dict[str, Any] = {"ID": call["call_id"]}
            said = a[index] if index < len(a) else None
            if said is not None:
                row["A_speaker_text"] = said["text"]
                row["A_time"] = said["start"]
            said = b[index] if index < len(b) else None
            if said is not None:
                row["B_speaker_text"] = said["text"]
                row["B_time"] = said["start"]
            rows.append(row)
        # Metadata on the first row of the call only, which is what a table
        # exported from a database looks like and what exercises the reader's
        # "first row that names it wins" rule.
        first = next(r for r in rows if r["ID"] == call["call_id"])
        for key in ("language", "engine", "confidence"):
            if call.get(key) not in (None, ""):
                first[key] = call[key]
    return rows


def _write(path: Path, comment: list[str], rows: list[dict]) -> None:
    path.write_text(
        json.dumps({"_comment": comment, "results": rows},
                   ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {path.relative_to(MOCKS.parent)} ({len(rows)} row(s))")


def _write_languages(path: Path, calls: list[dict]) -> None:
    path.write_text(
        json.dumps(
            {"_comment": LANGUAGES_COMMENT,
             "results_en": calls,
             "results_he": marked(calls)},
            ensure_ascii=False, indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {path.relative_to(MOCKS.parent)} ({len(calls)} call(s) x2)")


def main() -> None:
    calls = json.loads(SOURCE.read_text(encoding="utf-8"))["results"]
    _write(MOCKS / "transcripts-two-field.json", TWO_FIELD_COMMENT,
           two_field(calls))
    _write(MOCKS / "transcripts-rows.json", ROWS_COMMENT, turn_rows(calls))
    _write_languages(MOCKS / "transcripts-languages.json", calls)


if __name__ == "__main__":
    main()
