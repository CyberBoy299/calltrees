"""Write the payloads `viewer_smoke.mjs` drives the viewer with.

Built by the library itself rather than hand-written, so what the viewer is
handed in the harness is exactly what a running deployment hands it: the same
builder, the same score fold, the same identity and transcript parsers.

    PYTHONPATH=src python tools/viewer_payloads.py /tmp/viewer-fixtures

Four payloads come out, and each one is a case the viewer must survive:

    payload-full.json     everything on -- scores (including a batch that
                          failed, so the error colour is drawn), identity
                          cards with photos, transcripts
    payload-partial.json  a forest still growing, as `on_layer` publishes it
    payload-bare.json     none of the optional things, which must render
                          exactly as it always did
    payload-untimed.json  the same forest, with transcripts the service gave
                          no times for -- a turn with no offset must draw no
                          offset, never 0:00
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from calltrees import LocalCallSource, TreeParams, build_trees, load_calls, measure
from calltrees.engine.identity import apply_identities
from calltrees.engine.scores import apply_scores
from calltrees.engine.transcripts import apply_transcripts
from calltrees.identity import IdentityConfig, IdentityFetcher
from calltrees.scoring import ResponseShape
from calltrees.scoring.client import _logics
from calltrees.transcripts import (
    LanguageShape,
    TranscriptConfig,
    TranscriptFetcher,
)
from calltrees.transcripts import (
    ResponseShape as SpeechShape,  # the scorer has one of these too
)

ROOT = Path(__file__).resolve().parent.parent
MOCKS = ROOT / "mocks"

PARAMS = TreeParams(
    start_time="2026-07-20T00:00:00Z",
    end_time="2026-07-30T00:00:00Z",
    time_difference_between_calls=900,
    phone_numbers_expansion=["+15550000001", "+15550000004"],
    is_tree_up=True,
    max_layers=4,
    fan_out_limit=25,
)


def _load(name: str) -> dict:
    return json.loads((MOCKS / name).read_text(encoding="utf-8"))


def build(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    report = load_calls(str(MOCKS / "sample-records.json"))

    layers: list[dict] = []
    result = build_trees(
        LocalCallSource(report.calls), PARAMS,
        on_layer=lambda r: layers.append(_payload(r)),
    )

    # Scores, with one batch deliberately treated as failed so the harness
    # exercises the error state as well as scored and unscored.
    scores = {
        row["call_id"]: row["score"]
        for row in _load("scores.json")["results"]
        if isinstance(row.get("score"), int | float)
    }
    every = [node.call.call_id for node in result.walk()]
    broke = set(every[:3])
    for call_id in broke:
        scores.pop(call_id, None)
    reasons = {
        call_id: [
            {"label": "Called a flagged number", "weight": 0.6},
            {"label": "Outside working hours", "value": "03:12", "weight": 0.3},
            {"label": "Short call in a run", "detail": "4 calls in 6 minutes"},
        ]
        for call_id in list(scores)[:6]
    }
    # The named rules, read out of the mock through the real parser -- so the
    # harness drives the same shapes a service actually sends, including the
    # flag that fired with no score of its own.
    answers = _load("scores.json")["results"]
    shape = ResponseShape(logics_key="logics")
    logics = {
        row["call_id"]: _logics(row["logics"], shape)
        for row in answers
        if row.get("logics")
    }
    result.scores = apply_scores(
        result, scores, aggregate="mean", scale_min=0, scale_max=100,
        error="1 batch(es) failed: cannot reach the scoring service",
        failed=broke, reasons=reasons, logics=logics,
    )

    # Cards and transcripts, through the real parsers rather than by hand.
    identity = IdentityFetcher(IdentityConfig(enabled=True, url="http://mock"))
    cards = identity._parse(_load("identities.json"))
    result.identities = apply_identities(result, cards, asked=len(cards))

    # Everything the speech feature can carry, because this is the payload
    # that stands for "all of it on": two languages out of one answer, and
    # channels the config says are the call's own two sides. The untimed
    # payload below keeps the plain shape, so the fallback -- an engine label
    # nobody has mapped to a party -- is still exercised too.
    speech = TranscriptFetcher(TranscriptConfig(
        enabled=True, url="http://mock",
        response=SpeechShape(
            speaker_parties={"A": "caller", "B": "receiver"},
            languages=(
                LanguageShape("results_en", "en", "English"),
                LanguageShape("results_he", "he", "עברית"),
            ),
        ),
    ))
    items = speech._parse(_load("transcripts-languages.json"))
    result.transcripts = apply_transcripts(result, items, asked=len(items))

    full = _payload(result)
    bare = {"meta": full["meta"], "forests": full["forests"],
            "metrics": full["metrics"]}

    # The same forest with transcripts a service gave no times for -- the shape
    # that sends one whole field per side of the call. Its own payload because
    # the branch it exercises is a *missing* value: a turn with no offset must
    # draw no offset, and drawing 0:00 there would look exactly like a
    # measurement. Nothing else about the build differs.
    untimed_speech = TranscriptFetcher(TranscriptConfig(
        enabled=True, url="http://mock",
        response=SpeechShape(a_text_key="a_text", b_text_key="b_text"),
    ))
    untimed_items = untimed_speech._parse(_load("transcripts-two-field.json"))
    untimed = dict(full)
    untimed["transcripts"] = apply_transcripts(
        result, untimed_items, asked=len(untimed_items)
    ).as_dict()

    _write(out / "payload-full.json", full)
    _write(out / "payload-partial.json", layers[1] if len(layers) > 1 else layers[0])
    _write(out / "payload-bare.json", bare)
    _write(out / "payload-untimed.json", untimed)

    print(f"{result.size()} call(s) in {result.tree_count()} tree(s), "
          f"{len(layers)} layer snapshot(s)")
    applied = {
        logic.name for rows in result.scores.logics.values() for logic in rows
    }
    print(f"scores: {result.scores.scored_trees} scored, "
          f"{result.scores.failed_trees} failed | "
          f"logics: {len(applied)} distinct on {len(result.scores.logics)} call(s) | "
          f"cards: {len(result.identities.cards)} | "
          f"transcripts: {len(result.transcripts.items)}")
    timed = sum(1 for talk in untimed_items.values()
                for segment in talk.segments if segment.start is not None)
    print(f"untimed: {len(untimed_items)} transcript(s), {timed} timed turn(s)")
    print(f"wrote 4 payload(s) to {out}")


def _payload(result) -> dict:
    payload = result.as_dict()
    payload["metrics"] = measure(result).as_dict()
    return payload


def _write(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else "build/viewer-fixtures"))
