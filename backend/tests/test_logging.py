"""Structured logging: JSON shape, correlation ids, and error capture.

These pin the contract Filebeat/Elastic depend on -- one JSON object per line,
a stable set of fields, and a job_id that reaches every record a build emits.
"""

from __future__ import annotations

import json
import logging
import unittest

from calltrees.log import (
    ContextFilter,
    JsonFormatter,
    job_context,
    request_context,
)


def render(record: logging.LogRecord) -> dict:
    ContextFilter().filter(record)
    return json.loads(JsonFormatter().format(record))


def make(level=logging.INFO, msg="hi", **extra) -> logging.LogRecord:
    record = logging.LogRecord("calltrees.test", level, __file__, 1, msg, (), None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


class TestJsonFormatter(unittest.TestCase):
    def test_one_object_per_line_with_core_fields(self):
        data = render(make(msg="started"))
        self.assertEqual(data["service"], "calltrees")
        self.assertEqual(data["level"], "INFO")
        self.assertEqual(data["logger"], "calltrees.test")
        self.assertEqual(data["message"], "started")
        self.assertIn("@timestamp", data)

    def test_output_is_a_single_line(self):
        line = JsonFormatter().format(make(msg="line one\nline two"))
        self.assertNotIn("\n", line)  # embedded newlines are escaped, stay one line
        self.assertEqual(json.loads(line)["message"], "line one\nline two")

    def test_extra_fields_are_promoted(self):
        data = render(make(msg="provider error", event="provider.error",
                           http_status=400, provider_url="https://x/api"))
        self.assertEqual(data["event"], "provider.error")
        self.assertEqual(data["http_status"], 400)
        self.assertEqual(data["provider_url"], "https://x/api")

    def test_exception_is_captured(self):
        try:
            raise ValueError("boom")
        except ValueError:
            import sys
            record = make(level=logging.ERROR, msg="crashed")
            record.exc_info = sys.exc_info()
        data = render(record)
        self.assertIn("ValueError: boom", data["exception"])

    def test_no_correlation_ids_when_unset(self):
        data = render(make())
        self.assertNotIn("job_id", data)
        self.assertNotIn("request_id", data)


class TestCorrelation(unittest.TestCase):
    def test_job_context_stamps_the_id(self):
        with job_context("job123"):
            data = render(make())
        self.assertEqual(data["job_id"], "job123")

    def test_request_context_stamps_the_id(self):
        with request_context("req456"):
            data = render(make())
        self.assertEqual(data["request_id"], "req456")

    def test_context_is_cleared_on_exit(self):
        with job_context("job123"):
            pass
        data = render(make())
        self.assertNotIn("job_id", data)

    def test_ids_nest(self):
        with request_context("req456"), job_context("job123"):
            data = render(make())
        self.assertEqual(data["request_id"], "req456")
        self.assertEqual(data["job_id"], "job123")


if __name__ == "__main__":
    unittest.main()
