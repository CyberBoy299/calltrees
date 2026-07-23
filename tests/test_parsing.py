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
