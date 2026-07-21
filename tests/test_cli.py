"""Config loading and the command line, end to end."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from calltrees import ConfigError, load_config
from calltrees.cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE, _default_argv, main
from calltrees.sampledata import build_sample


class CliBase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name)
        self.records = self.path / "records.json"
        self.records.write_text(json.dumps(build_sample(background_calls=20)),
                                encoding="utf-8")

    def run_cli(self, *argv) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def build_args(self, *extra) -> list[str]:
        return ["build", str(self.records),
                "--start-time", "2026-07-20T11:55:00Z",
                "--end-time", "2026-07-20T12:05:00Z",
                "--window", "300",
                "--seeds", "+15550100001",
                "--is-tree-up",
                "--max-layers", "4",
                "--minimal-call-length", "30", *extra]


class TestBuild(CliBase):
    def test_tree_to_stdout(self):
        code, out, _ = self.run_cli(*self.build_args())
        self.assertEqual(code, EXIT_OK)
        self.assertIn("#c001", out)
        self.assertIn("#c008", out)

    def test_html_written_to_file(self):
        target = self.path / "out.html"
        code, _, _ = self.run_cli(*self.build_args("--format", "html",
                                                   "--out", str(target)))
        self.assertEqual(code, EXIT_OK)
        self.assertTrue(target.exists())
        self.assertIn("renderViewer", target.read_text(encoding="utf-8"))

    def test_json_format(self):
        code, out, _ = self.run_cli(*self.build_args("--format", "json"))
        payload = json.loads(out)
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(len(payload["forests"][0]["trees"]), 2)

    def test_csv_format(self):
        code, out, _ = self.run_cli(*self.build_args("--format", "csv"))
        self.assertEqual(code, EXIT_OK)
        self.assertIn("parent_call_id", out.splitlines()[0])

    def test_direction_flag(self):
        code, out, _ = self.run_cli(
            "build", str(self.records), "--start-time", "2026-07-20T11:25:00Z",
            "--end-time", "2026-07-20T11:35:00Z",
            "--window", "300", "--seeds", "+15550100009", "--is-tree-down",
            "--max-layers", "4", "--minimal-call-length", "30")
        self.assertEqual(code, EXIT_OK)
        self.assertIn("#c008", out)

    def test_fan_out_limit_accepted(self):
        code, _, _ = self.run_cli(*self.build_args("--fan-out-limit", "2"))
        self.assertEqual(code, EXIT_OK)

    def test_missing_required_flags(self):
        code, _, err = self.run_cli("build", str(self.records))
        self.assertEqual(code, EXIT_USAGE)
        self.assertIn("--start-time", err)

    def test_missing_file(self):
        code, _, err = self.run_cli(*[
            "build", str(self.path / "nope.json"),
            "--start-time", "2026-07-20T11:55:00Z",
            "--end-time", "2026-07-20T12:05:00Z",
            "--window", "300", "--seeds", "+1"])
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("no such file", err)

    def test_verbose_reports_progress_on_stderr(self):
        code, out, err = self.run_cli(*self.build_args("--verbose"))
        self.assertEqual(code, EXIT_OK)
        self.assertIn("layer", err)
        self.assertNotIn("layer 0:", out)  # progress must not pollute stdout


class TestSample(CliBase):
    def test_writes_records(self):
        target = self.path / "s.json"
        code, out, _ = self.run_cli("sample", "--out", str(target))
        self.assertEqual(code, EXIT_OK)
        self.assertIn("wrote", out)
        self.assertGreater(len(json.loads(target.read_text(encoding="utf-8"))), 12)


class TestConfig(CliBase):
    def write_config(self, **overrides) -> Path:
        payload = {
            "start_time": "2026-07-20T11:55:00Z",
            "end_time": "2026-07-20T12:05:00Z",
            "time_difference_between_calls": 300,
            "phone_numbers_expansion": ["+15550100001"],
            "is_tree_up": True,
            "max_layers": 4,
            "minimal_call_length": 30,
            "source": {"type": "file", "path": str(self.records)},
        }
        payload.update(overrides)
        target = self.path / "job.json"
        target.write_text(json.dumps(payload), encoding="utf-8")
        return target

    def test_build_from_config(self):
        code, out, _ = self.run_cli("build", "--config", str(self.write_config()))
        self.assertEqual(code, EXIT_OK)
        self.assertIn("#c001", out)

    def test_validate_reports_resolved_params(self):
        code, out, err = self.run_cli("validate", str(self.write_config()))
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(json.loads(out)["params"]["tiers"], 5)
        self.assertIn("valid", err)

    def test_flags_override_config(self):
        code, out, _ = self.run_cli("build", "--config", str(self.write_config()),
                                    "--max-layers", "0", "--format", "json")
        self.assertEqual(json.loads(out)["meta"]["max_layers"], 0)

    def test_unknown_key_rejected(self):
        target = self.write_config(nonsense=1)
        with self.assertRaises(ConfigError):
            load_config(target)

    def test_missing_key_rejected(self):
        target = self.path / "bad.json"
        target.write_text(json.dumps({"start_time": "x"}), encoding="utf-8")
        with self.assertRaises(ConfigError):
            load_config(target)

    def test_http_source_needs_url(self):
        target = self.write_config(source={"type": "http"})
        with self.assertRaises(ConfigError):
            load_config(target)

    def test_bad_json_reports_clearly(self):
        target = self.path / "broken.json"
        target.write_text("{not json", encoding="utf-8")
        with self.assertRaises(ConfigError) as ctx:
            load_config(target)
        self.assertIn("not valid JSON", str(ctx.exception))


class TestFieldMapping(CliBase):
    def test_custom_schema_via_flags(self):
        renamed = [
            {"id": "z1", "a": "+15550100002", "b": "+15550100001",
             "begin": "2026-07-20T12:00:00Z", "finish": "2026-07-20T12:02:00Z"},
        ]
        target = self.path / "renamed.json"
        target.write_text(json.dumps(renamed), encoding="utf-8")
        code, out, _ = self.run_cli(
            "build", str(target), "--start-time", "2026-07-20T11:55:00Z",
            "--end-time", "2026-07-20T12:05:00Z",
            "--window", "300", "--seeds", "+15550100001", "--is-tree-up",
            "--field-call-id", "id", "--field-caller", "a",
            "--field-receiver", "b", "--field-start", "begin",
            "--field-end", "finish")
        self.assertEqual(code, EXIT_OK)
        self.assertIn("#z1", out)


class TestDefaultCommand(unittest.TestCase):
    """Bare `calltrees` must mean `calltrees serve`; anything else parses as given."""

    def test_empty_invocation_defaults_to_serve(self):
        self.assertEqual(_default_argv([]), ["serve"])

    def test_arguments_pass_through_untouched(self):
        self.assertEqual(_default_argv(["build", "x.json"]), ["build", "x.json"])
        self.assertEqual(_default_argv(["-h"]), ["-h"])


if __name__ == "__main__":
    unittest.main()
