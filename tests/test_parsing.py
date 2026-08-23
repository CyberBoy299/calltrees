"""Record parsing, normalisation, and file reading."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from calltrees import FieldMap, RecordError, load_calls, normalize_number, to_epoch
from calltrees.engine.parsing import parse_record, parse_records


class TestTimestamps(unittest.TestCase):
    def test_epoch_passthrough(self):
        self.assertEqual(to_epoch(1784548800), 1784548800.0)

    def test_iso_with_zulu(self):
        self.assertEqual(to_epoch("2026-07-20T12:00:00Z"), 1784548800.0)

    def test_naive_is_utc(self):
        self.assertEqual(to_epoch("2026-07-20T12:00:00"), to_epoch("2026-07-20T12:00:00Z"))

    def test_offset_respected(self):
        self.assertEqual(to_epoch("2026-07-20T14:00:00+02:00"), to_epoch("2026-07-20T12:00:00Z"))

    def test_garbage_rejected(self):
        for value in ["not a time", "", None, {}, True]:
            with self.assertRaises(RecordError):
                to_epoch(value)


class TestNormalisation(unittest.TestCase):
    def test_formatting_stripped(self):
        self.assertEqual(normalize_number("+1 (555) 010-0002"), "+15550100002")

    def test_plus_preserved(self):
        self.assertEqual(normalize_number("+15550100002"), "+15550100002")

    def test_national_form_kept_distinct(self):
        # deliberately NOT reconciled: guessing a country code merges strangers
        self.assertNotEqual(normalize_number("05551234"), normalize_number("+97255551234"))

    def test_none_is_empty(self):
        self.assertEqual(normalize_number(None), "")

    def test_the_fast_path_agrees_with_the_slow_one(self):
        """Already-normalised numbers skip the per-character scan, because this
        runs twice per record over a whole fetch. The shortcut has to return
        exactly what the scan would have, or two spellings of one number stop
        comparing equal and a tree quietly splits in two."""
        def slow(raw):
            if raw is None:
                return ""
            text = str(raw).strip()
            digits = "".join(ch for ch in text if ch.isdigit())
            return "+" + digits if text.startswith("+") else digits

        for value in ("+15550100002", "15550100002", "+1 (555) 010-0002",
                      "0555-1234", " +972 55 555 1234 ", "+", "", "abc",
                      "+abc", "12ab34", None, 15550100002, "++15550100002"):
            self.assertEqual(normalize_number(value), slow(value), repr(value))


class TestFieldMapCaching(unittest.TestCase):
    """required() is asked for once per record, so it is computed once per
    FieldMap instead. It still has to normalise, and stay immutable."""

    def test_required_is_normalised_to_tuples(self):
        fields = FieldMap(caller=["calling_party", "a_number"])
        self.assertEqual(
            fields.required()[0], ("calling_party", "a_number"))
        self.assertTrue(all(isinstance(spec, tuple) for spec in fields.required()))

    def test_required_is_the_same_object_every_call(self):
        fields = FieldMap()
        self.assertIs(fields.required(), fields.required())

    def test_a_single_key_still_becomes_a_one_tuple(self):
        self.assertEqual(FieldMap(caller="a_number").required()[0], ("a_number",))

    def test_two_field_maps_do_not_share_a_cache(self):
        self.assertNotEqual(
            FieldMap(caller="a").required(), FieldMap(caller="b").required())


class TestParseRecord(unittest.TestCase):
    def good(self, **overrides):
        base = {"call_id": "a", "caller": "1", "receiver": "2",
                "start_time": "2026-07-20T12:00:00Z", "end_time": "2026-07-20T12:01:00Z"}
        base.update(overrides)
        return base

    def test_round_trip(self):
        call = parse_record(self.good())
        self.assertEqual(call.call_id, "a")
        self.assertEqual(call.duration, 60.0)

    def test_missing_field_named(self):
        broken = self.good()
        del broken["receiver"]
        with self.assertRaises(RecordError) as ctx:
            parse_record(broken, index=7)
        self.assertIn("receiver", str(ctx.exception))
        self.assertEqual(ctx.exception.index, 7)

    def test_reversed_times_rejected(self):
        with self.assertRaises(RecordError) as ctx:
            parse_record(self.good(end_time="2026-07-20T11:00:00Z"))
        self.assertIn("precedes", str(ctx.exception))

    def test_zero_length_allowed(self):
        call = parse_record(self.good(end_time="2026-07-20T12:00:00Z"))
        self.assertEqual(call.duration, 0.0)

    def test_custom_field_map(self):
        fields = FieldMap(caller="a_number", receiver="b_number",
                          start="begin", end="finish", call_id="id")
        call = parse_record({"id": "z", "a_number": "1", "b_number": "2",
                             "begin": 100, "finish": 160}, fields)
        self.assertEqual((call.call_id, call.duration), ("z", 60.0))


class TestRejectionReasons(unittest.TestCase):
    """A batch fails for several reasons at once, and the log must say which.

    Reporting the count alongside ONE named row read as "one row is bad" --
    which is the opposite of what it meant, and left you unable to tell a wrong
    field mapping from a provider returning rows you do not want.
    """

    FIELDS = FieldMap(caller="A_PHONE", receiver="B_PHONE", start="START", end="END")

    def batch(self):
        good = [{"A_PHONE": "1", "B_PHONE": "2", "START": 0, "END": 60}] * 4
        no_b = [{"A_PHONE": "1", "START": 0, "END": 60}] * 100
        # each of these quotes a DIFFERENT bad value in its message
        bad_time = [{"A_PHONE": "1", "B_PHONE": "2", "START": f"nope-{i}", "END": 60}
                    for i in range(25)]
        reversed_times = [{"A_PHONE": "1", "B_PHONE": "2", "START": 60, "END": 0}] * 15
        return parse_records(good + no_b + bad_time + reversed_times, self.FIELDS)

    def test_every_reason_is_counted(self):
        self.assertEqual(self.batch().reasons(), [
            ("missing field(s): B_PHONE", 100),
            ("unreadable timestamp", 25),
            ("end_time precedes start_time", 15),
        ])

    def test_one_kind_however_many_values_it_quotes(self):
        # 25 different unreadable values, one reason -- otherwise the summary
        # is 25 groups of one and tells you nothing.
        report = self.batch()
        messages = {e.message for e in report.errors if e.kind == "unreadable timestamp"}
        self.assertEqual(len(messages), 25)
        self.assertEqual(dict(report.reasons())["unreadable timestamp"], 25)

    def test_why_reads_as_one_line(self):
        self.assertEqual(
            self.batch().why(),
            "100x missing field(s): B_PHONE; 25x unreadable timestamp; "
            "15x end_time precedes start_time",
        )

    def test_why_caps_the_list_and_says_it_capped(self):
        self.assertEqual(self.batch().why(top=1),
                         "100x missing field(s): B_PHONE (+2 other kind(s))")

    def test_ties_break_alphabetically_so_the_line_is_stable(self):
        report = parse_records([{"A_PHONE": "1", "START": 0, "END": 60},
                                {"B_PHONE": "2", "START": 0, "END": 60}], self.FIELDS)
        self.assertEqual([kind for kind, _ in report.reasons()],
                         ["missing field(s): A_PHONE", "missing field(s): B_PHONE"])

    def test_no_rejections_is_an_empty_line(self):
        report = parse_records([{"A_PHONE": "1", "B_PHONE": "2", "START": 0, "END": 60}],
                               self.FIELDS)
        self.assertEqual(report.reasons(), [])
        self.assertEqual(report.why(), "")

    def test_kind_defaults_to_the_message(self):
        # Most failures already say the same thing for every row that fails
        # that way; only the ones quoting a value need an explicit kind.
        error = RecordError("missing field(s): B_PHONE", index=4)
        self.assertEqual(error.kind, "missing field(s): B_PHONE")


class TestFieldFallbacks(unittest.TestCase):
    """A field may name several keys, tried in order.

    One mapping then covers a provider whose rows are not uniform -- an
    endpoint that renamed a column, a feed that merged two historical formats
    -- without a second registry entry per shape.
    """

    FIELDS = FieldMap(
        call_id=["id", "cdr_ref"],
        caller=["calling_party", "a_number"],
        receiver=["called_party", "b_number"],
        start=["connect_time", "begin"],
        end=["disconnect_time", "finish"],
    )

    def test_a_single_key_still_normalises_to_one_candidate(self):
        self.assertEqual(FieldMap().caller, ("caller",))

    def test_a_list_reads_back_as_a_tuple(self):
        self.assertEqual(self.FIELDS.caller, ("calling_party", "a_number"))

    def test_the_first_present_key_wins(self):
        call = parse_record({"id": "z", "calling_party": "1", "a_number": "9",
                             "called_party": "2", "connect_time": 100,
                             "disconnect_time": 160}, self.FIELDS)
        self.assertEqual(call.caller, "1")

    def test_it_falls_through_to_a_later_key(self):
        call = parse_record({"cdr_ref": "z", "a_number": "1", "b_number": "2",
                             "begin": 100, "finish": 160}, self.FIELDS)
        self.assertEqual((call.call_id, call.caller, call.receiver), ("z", "1", "2"))
        self.assertEqual(call.duration, 60.0)

    def test_rows_of_different_shapes_read_the_same(self):
        old = {"id": "one", "calling_party": "1", "called_party": "2",
               "connect_time": 100, "disconnect_time": 160}
        new = {"cdr_ref": "two", "a_number": "1", "b_number": "2",
               "begin": 100, "finish": 160}
        calls = [parse_record(old, self.FIELDS), parse_record(new, self.FIELDS)]
        self.assertEqual({(c.caller, c.receiver, c.duration) for c in calls},
                         {("1", "2", 60.0)})

    def test_a_null_counts_as_absent(self):
        # The case fallbacks exist for: every column returned, the ones with no
        # value nulled. Stopping at the first key because it technically exists
        # would defeat the whole mechanism.
        call = parse_record({"id": "z", "calling_party": None, "a_number": "1",
                             "called_party": "2", "connect_time": 100,
                             "disconnect_time": 160}, self.FIELDS)
        self.assertEqual(call.caller, "1")

    def test_none_of_the_candidates_present_is_a_rejection(self):
        with self.assertRaises(RecordError) as ctx:
            parse_record({"id": "z", "called_party": "2", "connect_time": 100,
                          "disconnect_time": 160}, self.FIELDS)
        # every key it tried is named, or you cannot tell what to fix
        self.assertIn("calling_party|a_number", str(ctx.exception))

    def test_optional_names_fall_back_too(self):
        fields = FieldMap(caller_name=["subscriber", "cust_name"])
        call = parse_record({"caller": "1", "receiver": "2", "start_time": 0,
                             "end_time": 60, "cust_name": " Ada "}, fields)
        self.assertEqual(call.caller_name, "Ada")

    def test_a_missing_optional_name_is_still_blank(self):
        fields = FieldMap(caller_name=["subscriber", "cust_name"])
        call = parse_record({"caller": "1", "receiver": "2",
                             "start_time": 0, "end_time": 60}, fields)
        self.assertEqual(call.caller_name, "")

    def test_call_id_falls_back_to_the_row_index(self):
        call = parse_record({"a_number": "1", "b_number": "2", "begin": 0,
                             "finish": 60}, self.FIELDS, index=4)
        self.assertEqual(call.call_id, "4")

    def test_an_empty_candidate_list_is_rejected(self):
        with self.assertRaises(ValueError):
            FieldMap(caller=[])


class TestParseRecords(unittest.TestCase):
    def test_collects_errors_without_stopping(self):
        report = parse_records([
            {"call_id": "ok", "caller": "1", "receiver": "2",
             "start_time": 0, "end_time": 60},
            {"call_id": "bad"},
            "not an object",
        ])
        self.assertEqual(len(report.calls), 1)
        self.assertEqual(len(report.errors), 2)
        self.assertEqual(report.read, 3)

    def test_strict_raises(self):
        with self.assertRaises(RecordError):
            parse_records([{"call_id": "bad"}], strict=True)

    def test_short_calls_counted_separately(self):
        report = parse_records([
            {"call_id": "s", "caller": "1", "receiver": "2", "start_time": 0, "end_time": 5},
        ], minimal_call_length=30)
        self.assertEqual(report.calls, [])
        self.assertEqual(report.too_short, 1)
        self.assertEqual(report.errors, [])

    def test_long_calls_counted_separately(self):
        """Their own counter, not `too_short`: opposite settings, opposite fix."""
        report = parse_records([
            {"call_id": "l", "caller": "1", "receiver": "2",
             "start_time": 0, "end_time": 7200},
        ], maximal_call_length=600)
        self.assertEqual(report.calls, [])
        self.assertEqual(report.too_long, 1)
        self.assertEqual(report.too_short, 0)
        self.assertEqual(report.read, 1)

    def test_a_call_of_exactly_the_maximum_is_kept(self):
        """The bound is inclusive at both ends, like minimal_call_length."""
        report = parse_records([
            {"call_id": "e", "caller": "1", "receiver": "2",
             "start_time": 0, "end_time": 600},
        ], minimal_call_length=600, maximal_call_length=600)
        self.assertEqual(len(report.calls), 1)

    def test_no_maximum_means_no_ceiling(self):
        """0 is off. A filter admitting only zero-length calls is not a thing."""
        report = parse_records([
            {"call_id": "l", "caller": "1", "receiver": "2",
             "start_time": 0, "end_time": 36000},
        ])
        self.assertEqual(len(report.calls), 1)

    def test_both_bounds_at_once(self):
        rows = [
            {"call_id": "short", "caller": "1", "receiver": "2",
             "start_time": 0, "end_time": 5},
            {"call_id": "just right", "caller": "1", "receiver": "2",
             "start_time": 0, "end_time": 120},
            {"call_id": "long", "caller": "1", "receiver": "2",
             "start_time": 0, "end_time": 9000},
        ]
        report = parse_records(rows, minimal_call_length=30,
                               maximal_call_length=600)
        self.assertEqual([call.call_id for call in report.calls], ["just right"])
        self.assertEqual((report.too_short, report.too_long), (1, 1))
        # Every row read is accounted for by exactly one of the four counters.
        self.assertEqual(report.read, 3)
        self.assertIn("above maximum length", report.summary())


class TestFileReading(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.records = [{"call_id": "a", "caller": "1", "receiver": "2",
                         "start_time": 0, "end_time": 60}]

    def write(self, name: str, text: str) -> Path:
        path = Path(self.dir.name) / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_json_array(self):
        path = self.write("a.json", json.dumps(self.records))
        self.assertEqual(len(load_calls(path).calls), 1)

    def test_wrapped_array(self):
        path = self.write("b.json", json.dumps({"records": self.records}))
        self.assertEqual(len(load_calls(path).calls), 1)

    def test_json_lines(self):
        path = self.write("c.jsonl", "\n".join(json.dumps(r) for r in self.records * 3))
        self.assertEqual(len(load_calls(path).calls), 3)

    def test_empty_file(self):
        path = self.write("d.json", "")
        self.assertEqual(load_calls(path).calls, [])


if __name__ == "__main__":
    unittest.main()
