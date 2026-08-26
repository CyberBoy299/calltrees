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
    LanguageShape,
    ResponseShape,
    TranscriptConfig,
    TranscriptConfigLoader,
    TranscriptFetcher,
    load_transcript_config,
    load_transcript_config_or_disable,
)

from .fixtures import example, source_for, up_params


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


def _two_channel(row, **shape):
    """One row from a service that answers with a field per side of the call."""
    fetched = _fetcher([{"results": [{"call_id": "c001", **row}]}],
                       response=ResponseShape(a_text_key="a_text",
                                              b_text_key="b_text", **shape))
    return fetched.fetch(["c001"]).items.get("c001")


def _said(talk):
    return [(segment.speaker, segment.text) for segment in talk.segments]


class TestTwoChannelShape(unittest.TestCase):
    """One field per side, turns marked by a separator.

    The shape a lot of telephony vendors answer in: no timed segments, but the
    channels were never mixed, so each side's speech comes back whole with a
    marker where the other side takes over.
    """

    def test_the_two_fields_are_read_alternately(self):
        talk = _two_channel({
            "a_text": "are you at the depot #stop# then take the rank",
            "b_text": "the gate is shut #stop# on my way",
        })
        self.assertEqual(_said(talk), [
            ("A", "are you at the depot"),
            ("B", "the gate is shut"),
            ("A", "then take the rank"),
            ("B", "on my way"),
        ])

    def test_the_separator_is_configurable(self):
        """Nothing assumes '#stop#'; a marker guessed wrong merges two people."""
        talk = _two_channel(
            {"a_text": "one<turn>three", "b_text": "two<turn>four"},
            turn_separator="<turn>",
        )
        self.assertEqual(_said(talk),
                         [("A", "one"), ("B", "two"),
                          ("A", "three"), ("B", "four")])

    def test_a_silent_turn_does_not_shift_the_speakers(self):
        """The reason both sides are split first and paired by index.

        Walking the fields and dropping empties as we went would read
        perfectly and put every later line in the wrong mouth.
        """
        talk = _two_channel({
            "a_text": "one #stop# #stop# three",
            "b_text": "two #stop# still me #stop# four",
        })
        self.assertEqual(_said(talk), [
            ("A", "one"),
            ("B", "two"),
            ("B", "still me"),
            ("A", "three"),
            ("B", "four"),
        ])

    def test_whoever_has_more_pieces_keeps_speaking(self):
        """An uneven pair is just the last word in a call."""
        talk = _two_channel({
            "a_text": "one #stop# three #stop# five",
            "b_text": "two",
        })
        self.assertEqual(_said(talk), [("A", "one"), ("B", "two"),
                                       ("A", "three"), ("A", "five")])

    def test_one_side_alone_is_a_transcript(self):
        talk = _two_channel({"b_text": "held the line #stop# and hung up"})
        self.assertEqual(_said(talk),
                         [("B", "held the line"), ("B", "and hung up")])

    def test_the_side_labels_are_configurable(self):
        talk = _two_channel(
            {"a_text": "hello", "b_text": "hi"},
            a_speaker="caller", b_speaker="callee",
        )
        self.assertEqual(_said(talk), [("caller", "hello"), ("callee", "hi")])

    def test_this_shape_carries_no_times(self):
        """Dividing the call up evenly would look exactly like a measurement.

        None rather than 0.0, all the way to the screen: every turn claiming to
        have been said at 0:00 is a measurement too, and one nobody made.
        """
        talk = _two_channel({"a_text": "hello", "b_text": "hi"})
        self.assertEqual([(s.start, s.end) for s in talk.segments],
                         [(None, None), (None, None)])

    def test_segments_win_when_a_service_sends_both(self):
        talk = _two_channel({
            "segments": [{"start": 0, "end": 1, "speaker": "X", "text": "timed"}],
            "a_text": "untimed", "b_text": "also untimed",
        })
        self.assertEqual(_said(talk), [("X", "timed")])

    def test_whole_text_still_works_when_the_two_fields_are_absent(self):
        """Configuring this shape must not break the rows that do not use it."""
        talk = _two_channel({"text": "the whole call, undivided"})
        self.assertEqual(_said(talk), [("", "the whole call, undivided")])

    def test_a_call_with_two_empty_fields_gets_no_entry(self):
        self.assertIsNone(_two_channel({"a_text": "", "b_text": ""}))

    def test_an_empty_separator_is_refused(self):
        """There would be no handover to find, and the loss would be silent."""
        with pytest.raises(ConfigError, match="turn_separator"):
            TranscriptConfig(
                enabled=True, url="http://speech.test",
                response=ResponseShape(a_text_key="a_text", turn_separator=""),
            ).validate()

    def test_the_shape_is_off_until_a_field_is_named(self):
        self.assertFalse(ResponseShape().two_channel)
        self.assertTrue(ResponseShape(a_text_key="a_text").two_channel)


def _rows(rows, **shape):
    """A service that answers a row per TURN: id, what A said, what B said."""
    fetched = _fetcher(
        [{"results": rows}],
        response=ResponseShape(id_key="ID", a_text_key="A_speaker_text",
                               b_text_key="B_speaker_text", **shape),
    )
    return fetched.fetch(["c001", "c002"]).items


def _timed(talk):
    return [(s.speaker, s.text, s.start) for s in talk.segments]


class TestRowPerTurn(unittest.TestCase):
    """A table of turns rather than a row per call.

    The same two-channel shape, sent one exchange at a time: the call id
    repeats down the table and each row holds one thing each side said, with
    the seconds after the call started that they said it.
    """

    def test_rows_sharing_a_call_id_are_one_conversation(self):
        items = _rows([
            {"ID": "c001", "A_speaker_text": "are you at the depot",
             "B_speaker_text": "the gate is shut"},
            {"ID": "c001", "A_speaker_text": "then take the rank",
             "B_speaker_text": "on my way"},
        ])
        self.assertEqual(_said(items["c001"]), [
            ("A", "are you at the depot"), ("B", "the gate is shut"),
            ("A", "then take the rank"), ("B", "on my way"),
        ])

    def test_a_second_row_never_replaces_the_first(self):
        """The bug this shape would have hit: a dict keyed by id keeps one row."""
        items = _rows([
            {"ID": "c001", "A_speaker_text": "first"},
            {"ID": "c001", "A_speaker_text": "second"},
            {"ID": "c001", "A_speaker_text": "third"},
        ])
        self.assertEqual([s.text for s in items["c001"].segments],
                         ["first", "second", "third"])

    def test_calls_are_kept_apart(self):
        items = _rows([
            {"ID": "c001", "A_speaker_text": "mine"},
            {"ID": "c002", "A_speaker_text": "not mine"},
            {"ID": "c001", "A_speaker_text": "mine again"},
        ])
        self.assertEqual([s.text for s in items["c001"].segments],
                         ["mine", "mine again"])
        self.assertEqual([s.text for s in items["c002"].segments], ["not mine"])

    def test_each_side_carries_the_time_it_was_said(self):
        items = _rows(
            [{"ID": "c001", "A_speaker_text": "hello", "A_time": 2,
              "B_speaker_text": "hi", "B_time": 5.5}],
            a_time_key="A_time", b_time_key="B_time",
        )
        self.assertEqual(_timed(items["c001"]),
                         [("A", "hello", 2.0), ("B", "hi", 5.5)])

    def test_the_times_order_the_two_halves_of_a_row(self):
        """B answering before A spoke again is B's row to lead."""
        items = _rows(
            [{"ID": "c001", "A_speaker_text": "second", "A_time": 9,
              "B_speaker_text": "first", "B_time": 4}],
            a_time_key="A_time", b_time_key="B_time",
        )
        self.assertEqual(_said(items["c001"]), [("B", "first"), ("A", "second")])

    def test_rows_keep_the_order_they_arrived_in(self):
        """Within a row the times decide; across rows the service does."""
        items = _rows(
            [{"ID": "c001", "A_speaker_text": "later", "A_time": 30},
             {"ID": "c001", "A_speaker_text": "earlier", "A_time": 5}],
            a_time_key="A_time", b_time_key="B_time",
        )
        self.assertEqual([s.text for s in items["c001"].segments],
                         ["later", "earlier"])

    def test_a_side_that_sat_the_turn_out_leaves_no_segment(self):
        items = _rows(
            [{"ID": "c001", "A_speaker_text": "", "A_time": 0,
              "B_speaker_text": "just me", "B_time": 3}],
            a_time_key="A_time", b_time_key="B_time",
        )
        self.assertEqual(_timed(items["c001"]), [("B", "just me", 3.0)])

    def test_a_time_of_zero_is_a_time(self):
        """The first word of a call is at 0:00, and that is measured."""
        items = _rows(
            [{"ID": "c001", "A_speaker_text": "hello", "A_time": 0}],
            a_time_key="A_time",
        )
        self.assertEqual(items["c001"].segments[0].start, 0.0)

    def test_no_time_column_means_no_times(self):
        items = _rows([{"ID": "c001", "A_speaker_text": "hello"}])
        self.assertIsNone(items["c001"].segments[0].start)

    def test_times_read_in_milliseconds_where_the_service_answers_in_them(self):
        items = _rows(
            [{"ID": "c001", "A_speaker_text": "hello", "A_time": 3400}],
            a_time_key="A_time",
        )
        self.assertEqual(items["c001"].segments[0].start, 3400.0)
        scaled = _fetcher(
            [{"results": [{"ID": "c001", "A_speaker_text": "hello",
                           "A_time": 3400}]}],
            time_scale=0.001,
            response=ResponseShape(id_key="ID", a_text_key="A_speaker_text",
                                   b_text_key="B_speaker_text",
                                   a_time_key="A_time"),
        ).fetch(["c001"]).items
        self.assertAlmostEqual(scaled["c001"].segments[0].start, 3.4)

    def test_a_time_sent_as_a_string_is_still_a_time(self):
        """A table exported through a spreadsheet sends "12.5" and means it."""
        items = _rows(
            [{"ID": "c001", "A_speaker_text": "hello", "A_time": "12.5"}],
            a_time_key="A_time",
        )
        self.assertEqual(items["c001"].segments[0].start, 12.5)

    def test_one_call_keeps_one_language_however_many_rows_carried_it(self):
        items = _rows([
            {"ID": "c001", "A_speaker_text": "hello"},
            {"ID": "c001", "B_speaker_text": "hi", "language": "he",
             "engine": "whisper-lg"},
        ])
        self.assertEqual(items["c001"].language, "he")
        self.assertEqual(items["c001"].engine, "whisper-lg")

    def test_a_row_with_no_call_id_is_dropped(self):
        items = _rows([
            {"A_speaker_text": "whose call is this"},
            {"ID": "c001", "A_speaker_text": "mine"},
        ])
        self.assertEqual(list(items), ["c001"])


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
        config = TranscriptConfigLoader().load(example("transcripts.example.json"))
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


# ---------------------------------------------------------------------------
# One answer, several languages
# ---------------------------------------------------------------------------
# A service that transcribes a call and also translates it returns both from
# ONE request, as an array per language shaped identically. The tests that
# matter are about what happens when that promise is only half kept: a
# language missing from an answer must cost that language and nothing else,
# because the words that did come back are still worth reading.


def _bilingual(body, **shape):
    languages = (
        LanguageShape("res_en", "en", "English"),
        LanguageShape("res_he", "he", "עברית"),
    )
    return _fetcher([body], response=ResponseShape(languages=languages, **shape))


class TestSeveralLanguages(unittest.TestCase):
    BODY = {
        "res_en": [{"call_id": "c001", "segments": [
            {"start": 1, "end": 2, "speaker": "A", "text": "are you at the depot"},
        ]}],
        "res_he": [{"call_id": "c001", "segments": [
            {"start": 1, "end": 2, "speaker": "A", "text": "אתה במוסך"},
        ]}],
    }

    def test_the_first_language_is_primary_and_the_rest_ride_along(self):
        talk = _bilingual(self.BODY).fetch(["c001"]).items["c001"]

        self.assertEqual(talk.language, "en")
        self.assertEqual(talk.label, "English")
        self.assertEqual(talk.segments[0].text, "are you at the depot")
        self.assertEqual([other.language for other in talk.alternates], ["he"])
        self.assertEqual(talk.alternates[0].segments[0].text, "אתה במוסך")

    def test_one_call_one_entry_however_many_languages(self):
        """Not two transcripts: one conversation, rendered twice."""
        items = _bilingual(self.BODY).fetch(["c001"]).items
        self.assertEqual(list(items), ["c001"])

    def test_alternates_never_nest(self):
        talk = _bilingual(self.BODY).fetch(["c001"]).items["c001"]
        self.assertEqual([other.alternates for other in talk.alternates], [()])

    def test_a_language_missing_from_the_answer_costs_only_that_language(self):
        body = {"res_en": self.BODY["res_en"]}
        talk = _bilingual(body).fetch(["c001"]).items["c001"]

        self.assertEqual(talk.language, "en")
        self.assertEqual(talk.alternates, ())

    def test_an_answer_with_none_of_them_is_an_error(self):
        fetched = _bilingual({"something_else": []}).fetch(["c001"])
        self.assertEqual(fetched.items, {})
        self.assertIn("res_en", fetched.error)

    def test_the_configured_language_names_the_array_it_came_out_of(self):
        """A row that repeats a language cannot override the key it was under."""
        body = {
            "res_en": [{"call_id": "c001", "language": "fr", "text": "bonjour"}],
            "res_he": [{"call_id": "c001", "text": "שלום"}],
        }
        talk = _bilingual(body).fetch(["c001"]).items["c001"]
        self.assertEqual(talk.language, "en")

    def test_every_language_reaches_the_payload(self):
        payload = _bilingual(self.BODY).fetch(["c001"]).items["c001"].as_dict()
        self.assertEqual(payload["language"], "en")
        self.assertEqual([o["language"] for o in payload["alternates"]], ["he"])

    def test_a_single_language_payload_carries_no_alternates_key(self):
        """The shape every existing consumer already reads, untouched."""
        talk = _fetcher([{"results": [{"call_id": "c001", "text": "hi"}]}]) \
            .fetch(["c001"]).items["c001"]
        self.assertNotIn("alternates", talk.as_dict())


# ---------------------------------------------------------------------------
# Which side of the call a speaker is
# ---------------------------------------------------------------------------
# Never inferred. Where a service's channels ARE the two parties, the config
# says so and the segment carries it; where nothing says so, the label stays
# the engine's and the views claim nothing.


class TestSpeakerParties(unittest.TestCase):
    PARTIES = {"A": "caller", "B": "receiver"}

    def test_segments_carry_the_party_the_config_named(self):
        fetched = _fetcher([{"results": [{"call_id": "c001", "segments": [
            {"speaker": "A", "text": "one"},
            {"speaker": "B", "text": "two"},
            {"speaker": "C", "text": "three"},
        ]}]}], response=ResponseShape(speaker_parties=self.PARTIES))

        said = fetched.fetch(["c001"]).items["c001"].segments
        self.assertEqual([s.party for s in said], ["caller", "receiver", ""])
        # The engine's own label is kept, not replaced.
        self.assertEqual([s.speaker for s in said], ["A", "B", "C"])

    def test_the_two_channel_shape_carries_it_too(self):
        fetched = _fetcher(
            [{"results": [{"call_id": "c001", "a_text": "one", "b_text": "two"}]}],
            response=ResponseShape(a_text_key="a_text", b_text_key="b_text",
                                   speaker_parties=self.PARTIES),
        )
        said = fetched.fetch(["c001"]).items["c001"].segments
        self.assertEqual([(s.speaker, s.party) for s in said],
                         [("A", "caller"), ("B", "receiver")])

    def test_without_the_config_nothing_is_claimed(self):
        fetched = _fetcher([{"results": [{"call_id": "c001", "segments": [
            {"speaker": "A", "text": "one"},
        ]}]}])
        said = fetched.fetch(["c001"]).items["c001"].segments
        self.assertEqual(said[0].party, "")
        self.assertEqual(said[0].speaker, "A")


class TestNewConfigIsChecked(unittest.TestCase):
    def test_a_party_that_is_neither_side_is_refused(self):
        with self.assertRaises(ConfigError) as raised:
            TranscriptConfig(
                enabled=True, url="http://x",
                response=ResponseShape(speaker_parties={"A": "the caller"}),
            ).validate()
        self.assertIn("caller, receiver", str(raised.exception))

    def test_a_language_needs_a_key_and_a_name(self):
        for entry in (LanguageShape(language="en"), LanguageShape(list_key="res")):
            with self.assertRaises(ConfigError):
                TranscriptConfig(
                    enabled=True, url="http://x",
                    response=ResponseShape(languages=(entry,)),
                ).validate()

    def test_one_language_one_key(self):
        with self.assertRaises(ConfigError) as raised:
            TranscriptConfig(
                enabled=True, url="http://x",
                response=ResponseShape(languages=(
                    LanguageShape("a", "en"), LanguageShape("b", "en"),
                )),
            ).validate()
        self.assertIn("twice", str(raised.exception))

    def test_the_example_config_reads(self):
        config = load_transcript_config(example("transcripts.example.json"))
        self.assertEqual(config.response.speaker_parties, {})
