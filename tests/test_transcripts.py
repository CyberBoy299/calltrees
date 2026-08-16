"""Speech to text: the planning, the fold, the config, the client, on demand.

Split the way the feature is, like the scoring and identity suites. Three
things here are worth more than the plumbing tests around them:

  * **offsets, not epochs.** Segment times are seconds from the start of the
    call, and `time_scale` is what makes an engine that answers in
    milliseconds correct rather than a thousand times wrong.
  * **an empty transcript is not a silent call.** A service that returns
    nothing for a call leaves it with no entry at all, because "nothing was
    said" and "nobody listened" are different and only the second is true.
  * **on demand is a real path.** A build's sweep is capped; the call a reader
    opens is never the one that gets dropped, and asking for it must not be
    subject to the cap that exists to bound a speculative sweep.

    python -m pytest tests/test_transcripts.py -q
"""

from __future__ import annotations

import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi.testclient import TestClient

from calltrees import ConfigError, build_trees
from calltrees.app import create_app
from calltrees.engine.sampledata import build_sample
from calltrees.engine.transcripts import (
    Transcript,
    TranscriptBook,
    TranscriptSegment,
    apply_transcripts,
    plan_transcripts,
)
from calltrees.settings import Settings
from calltrees.transcripts import (
    ResponseShape,
    TranscriptConfig,
    TranscriptConfigLoader,
    TranscriptFetcher,
    load_transcript_config_or_disable,
)

from .fixtures import source_for, up_params


def _built(**overrides):
    return build_trees(source_for(), up_params(**overrides))


def _talk(call_id="c001", **kw):
    return Transcript(
        call_id=call_id,
        segments=(TranscriptSegment(start=0.0, end=2.0, speaker="A",
                                    text="hello"),),
        **kw,
    )


class TestPlanTranscripts(unittest.TestCase):
    def setUp(self):
        self.result = _built()

    def test_every_call_is_asked_about_once(self):
        planned = plan_transcripts(self.result)
        self.assertEqual(set(planned),
                         {n.call.call_id for n in self.result.walk()})
        self.assertEqual(len(planned), len(set(planned)))

    def test_order_is_stable_across_runs(self):
        self.assertEqual(plan_transcripts(self.result), plan_transcripts(_built()))


class TestApplyTranscripts(unittest.TestCase):
    def setUp(self):
        self.result = _built()

    def test_transcripts_for_calls_in_the_forest_are_kept(self):
        book = apply_transcripts(self.result, {"c001": _talk()})
        self.assertIn("c001", book.items)

    def test_transcripts_for_calls_that_are_not_here_are_dropped_and_counted(self):
        book = apply_transcripts(self.result, {
            "c001": _talk(),
            "elsewhere": _talk("elsewhere"),
        })
        self.assertEqual(list(book.items), ["c001"])
        self.assertEqual(book.unknown_ids, 1)

    def test_the_payload_omits_transcripts_entirely_when_there_are_none(self):
        self.assertNotIn("transcripts", self.result.as_dict())

    def test_the_payload_carries_them_once_attached(self):
        self.result.transcripts = apply_transcripts(self.result, {"c001": _talk()})
        payload = self.result.as_dict()
        self.assertEqual(
            payload["transcripts"]["items"]["c001"]["segments"][0]["text"], "hello"
        )

    def test_a_book_can_grow_after_the_build(self):
        """The one thing this feature has that scores and cards do not."""
        book = apply_transcripts(self.result, {})
        self.assertEqual(book.items, {})
        book.add(_talk("c002"))
        self.assertIn("c002", book.items)

    def test_whole_text_reads_as_prose(self):
        talk = Transcript(call_id="c001", segments=(
            TranscriptSegment(text="one"), TranscriptSegment(text="two"),
        ))
        self.assertEqual(talk.text, "one two")


class StubTransport:
    def __init__(self, answers):
        self.answers = list(answers)
        self.sent = []

    def __call__(self, payload):
        self.sent.append(payload)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def _fetcher(answers, **config):
    fetcher = TranscriptFetcher(TranscriptConfig(
        enabled=True, url="http://speech.test", **config
    ))
    fetcher._post = StubTransport(answers)
    return fetcher


class TestFetcherShapes(unittest.TestCase):
    def test_segments_with_speakers_and_times(self):
        fetched = _fetcher([{"results": [{
            "call_id": "c001", "language": "en", "engine": "whisper",
            "segments": [
                {"start": 0, "end": 3.4, "speaker": "A", "text": "hi"},
                {"start": 3.6, "end": 8, "speaker": "B", "text": "hello"},
            ],
        }]}]).fetch(["c001"])
        talk = fetched.items["c001"]
        self.assertEqual(len(talk.segments), 2)
        self.assertEqual(talk.segments[1].speaker, "B")
        self.assertEqual(talk.language, "en")
        self.assertEqual(talk.engine, "whisper")

    def test_whole_text_becomes_one_segment(self):
        """A service that cannot diarise is not a broken one."""
        fetched = _fetcher([{"results": [
            {"call_id": "c001", "text": "the whole call, undivided"},
        ]}]).fetch(["c001"])
        talk = fetched.items["c001"]
        self.assertEqual(len(talk.segments), 1)
        self.assertEqual(talk.segments[0].text, "the whole call, undivided")
        self.assertEqual(talk.segments[0].speaker, "")

    def test_a_call_with_nothing_said_gets_no_entry(self):
        """Not an empty transcript: that would claim the call was silent."""
        fetched = _fetcher([{"results": [{"call_id": "c001", "segments": []}]}]) \
            .fetch(["c001"])
        self.assertEqual(fetched.items, {})

    def test_milliseconds_become_seconds(self):
        fetched = _fetcher([{"results": [{
            "call_id": "c001",
            "segments": [{"start": 3400, "end": 8000, "text": "hi"}],
        }]}], time_scale=0.001).fetch(["c001"])
        segment = fetched.items["c001"].segments[0]
        self.assertAlmostEqual(segment.start, 3.4)
        self.assertAlmostEqual(segment.end, 8.0)

    def test_a_bare_map_of_call_id_to_transcript(self):
        fetcher = _fetcher([{"c001": {"text": "hi"}}],
                           response=ResponseShape(list_key=""))
        self.assertIn("c001", fetcher.fetch(["c001"]).items)

    def test_ids_not_asked_for_are_dropped(self):
        fetched = _fetcher([{"results": [
            {"call_id": "c001", "text": "mine"},
            {"call_id": "other", "text": "somebody else's"},
        ]}]).fetch(["c001"])
        self.assertEqual(list(fetched.items), ["c001"])

    def test_confidence_of_none_is_not_zero(self):
        fetched = _fetcher([{"results": [
            {"call_id": "c001", "segments": [{"text": "hi"}]},
        ]}]).fetch(["c001"])
        self.assertIsNone(fetched.items["c001"].segments[0].confidence)


class TestCapAndDemand(unittest.TestCase):
    def test_a_sweep_respects_the_cap(self):
        fetcher = _fetcher([{"results": []}], max_calls=1)
        fetched = fetcher.fetch(["a", "b", "c"])
        self.assertEqual(fetched.truncated, 2)
        self.assertEqual(fetcher._post.sent[0]["call_ids"], ["a"])

    def test_one_call_asked_for_deliberately_ignores_the_cap(self):
        """The cap bounds a speculative sweep. This is the opposite of one."""
        fetcher = _fetcher([{"results": [{"call_id": "z", "text": "hi"}]}],
                           max_calls=1)
        fetched = fetcher.fetch(["x", "y", "z"], cap=False)
        self.assertEqual(fetched.truncated, 0)
        self.assertEqual(fetcher._post.sent[0]["call_ids"], ["x", "y", "z"])
        self.assertIn("z", fetched.items)

    def test_calls_are_batched(self):
        fetcher = _fetcher([{"results": []}, {"results": []}], batch_size=2)
        fetcher.fetch(["a", "b", "c"])
        self.assertEqual([len(sent["call_ids"]) for sent in fetcher._post.sent],
                         [2, 1])


class TestFetcherIsolatesFailure(unittest.TestCase):
    def test_a_transport_failure_is_reported_not_raised(self):
        fetched = _fetcher([RuntimeError("connection refused")]).fetch(["c001"])
        self.assertEqual(fetched.items, {})
        self.assertIn("connection refused", fetched.error)

    def test_an_unconfigured_fetcher_explains_itself(self):
        fetched = TranscriptFetcher(TranscriptConfig()).fetch(["c001"])
        self.assertIn("not configured", fetched.error)

    def test_nothing_to_fetch_is_not_an_error(self):
        self.assertEqual(TranscriptFetcher(TranscriptConfig()).fetch([]).error, "")


class TestTranscriptConfig(unittest.TestCase):
    def test_a_missing_file_disables_the_feature(self):
        self.assertFalse(TranscriptConfigLoader().load("nope.json").enabled)

    def test_the_shipped_example_is_valid(self):
        config = TranscriptConfigLoader().load("config/transcripts.example.json")
        self.assertTrue(config.enabled)
        self.assertEqual(config.time_scale, 1)

    def test_a_zero_time_scale_is_an_error(self):
        with self.assertRaises(ConfigError):
            TranscriptConfig(time_scale=0).validate()

    def test_an_unknown_key_is_an_error(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "transcripts.json"
            path.write_text(json.dumps({"enabled": True, "url": "http://x",
                                        "batch": 3}), encoding="utf-8")
            with self.assertRaises(ConfigError):
                TranscriptConfigLoader().load(path)

    def test_a_broken_file_disables_the_feature_it_does_not_raise(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "transcripts.json"
            path.write_text("{ not json", encoding="utf-8")
            self.assertFalse(load_transcript_config_or_disable(path).enabled)


class TestBookShape(unittest.TestCase):
    def test_as_dict_is_json_safe(self):
        book = TranscriptBook(items={"c001": _talk()}, asked=1)
        json.dumps(book.as_dict())   # must not raise
        self.assertEqual(book.missing_ids, 0)

    def test_calls_asked_about_that_never_came_back_are_missing(self):
        book = TranscriptBook(items={"c001": _talk()}, asked=4)
        self.assertEqual(book.missing_ids, 3)


# --------------------------------------------------------------------------
# the on-demand endpoint
# --------------------------------------------------------------------------

PARAMS = {
    "start_time": "2026-07-20T11:55:00Z",
    "end_time": "2026-07-20T12:05:00Z",
    "time_difference_between_calls": 300,
    "phone_numbers_expansion": ["+15550100001"],
    "is_tree_up": True,
    "max_layers": 4,
    "minimal_call_length": 30,
}


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    path = tmp_path / "records.json"
    path.write_text(json.dumps(build_sample()), encoding="utf-8")
    registry = {"providers": {"sample": {"source": {"type": "file",
                                                    "path": str(path)}}}}
    registry_path = tmp_path / "providers.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")

    settings = Settings(
        registry_path=str(registry_path),
        llm_config_path=str(tmp_path / "none.json"),
        scoring_config_path=str(tmp_path / "none.json"),
        identity_config_path=str(tmp_path / "none.json"),
        transcripts_config_path=str(tmp_path / "none.json"),
        max_workers=2,
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def _run(client: TestClient, timeout: float = 15.0) -> dict:
    created = client.post("/api/builds", json={"provider": "sample",
                                               "params": PARAMS})
    job_id = created.json()["id"]
    deadline = time.time() + timeout
    while time.time() < deadline:
        view = client.get(f"/api/builds/{job_id}").json()
        if view["status"] in ("done", "error"):
            view["id"] = job_id
            return view
        time.sleep(0.02)
    raise AssertionError("build did not finish")


def test_health_reports_the_two_new_features(client: TestClient):
    features = client.get("/api/health").json()["features"]
    assert "identities" in features
    assert "transcripts" in features
    # Nothing configured in this fixture, so both are off and the UI hides them.
    assert features["identities"] is False
    assert features["transcripts"] is False


def test_asking_for_a_call_that_is_not_in_the_build(client: TestClient):
    view = _run(client)
    answer = client.get(f"/api/builds/{view['id']}/transcript/not-a-call")
    assert answer.status_code == 409
    assert "not in this build" in answer.json()["detail"]


def test_asking_with_no_service_configured_says_so(client: TestClient):
    view = _run(client)
    payload = client.get(f"/api/builds/{view['id']}/result?format=json").json()
    call_id = payload["forests"][0]["trees"][0]["roots"][0]["call_id"]
    answer = client.get(f"/api/builds/{view['id']}/transcript/{call_id}")
    assert answer.status_code == 409
    assert "not configured" in answer.json()["detail"]


def test_asking_about_an_unknown_job_is_404(client: TestClient):
    assert client.get("/api/builds/nope/transcript/c001").status_code == 404
