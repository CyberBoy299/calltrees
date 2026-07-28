"""Renderers and metrics."""

from __future__ import annotations

import csv
import io
import json
import re
import unittest

from calltrees import build_trees, measure
from calltrees.render import render_csv, render_dot, render_html, render_json, render_text

from .fixtures import at, number, record, source_for, up_params


class RenderBase(unittest.TestCase):
    def setUp(self):
        self.result = build_trees(source_for(), up_params())


class TestOptionalNames(unittest.TestCase):
    """caller_name/receiver_name are optional: present, they show as
    'number (Name)'; absent, the bare phone number is shown -- never a stray
    '()' or a blank where a party should be. Names are per-record, so the same
    number can be named on one call and not another."""

    def setUp(self):
        # Two calls into the sink. 'named' labels both parties; 'anon' labels
        # neither -- including the sink, which 'named' did name, proving the
        # fallback is per-record and not per-number.
        records = [
            {"call_id": "named", "caller": number(2), "receiver": number(1),
             "caller_name": "Ada Lovelace", "receiver_name": "Grace Hopper",
             "start_time": at(0), "end_time": at(2)},
            {"call_id": "anon", "caller": number(3), "receiver": number(1),
             "start_time": at(-1), "end_time": at(1)},
        ]
        self.result = build_trees(
            source_for(records), up_params(phone_numbers_expansion=[number(1)]))

    def _node(self, call_id):
        for node in self.result.walk():
            if node.call.call_id == call_id:
                return node
        raise AssertionError(f"no node {call_id!r}")

    def test_parsed_names_default_to_empty(self):
        self.assertEqual(self._node("named").call.caller_name, "Ada Lovelace")
        self.assertEqual(self._node("anon").call.caller_name, "")
        self.assertEqual(self._node("anon").call.receiver_name, "")

    def test_as_dict_carries_names(self):
        self.assertEqual(self._node("named").call.as_dict()["caller_name"], "Ada Lovelace")
        self.assertEqual(self._node("anon").call.as_dict()["caller_name"], "")

    def test_text_shows_name_when_present_and_number_when_not(self):
        lines = render_text(self.result).splitlines()
        named = next(x for x in lines if "#named" in x)
        anon = next(x for x in lines if "#anon" in x)
        self.assertIn(f"{number(2)} (Ada Lovelace)", named)
        self.assertIn("(Grace Hopper)", named)
        # the unnamed call shows bare numbers, with no name parentheses at all
        self.assertIn(number(3), anon)
        self.assertNotIn("(", anon.split("[", 1)[0])  # nothing before the [time] bracket

    def test_csv_column_empty_when_unnamed(self):
        rows = {r["call_id"]: r for r in csv.DictReader(io.StringIO(render_csv(self.result)))}
        self.assertEqual(rows["named"]["caller_name"], "Ada Lovelace")
        self.assertEqual(rows["anon"]["caller_name"], "")
        self.assertEqual(rows["anon"]["caller"], number(3))  # number always present


class TestText(RenderBase):
    def test_contains_every_call(self):
        out = render_text(self.result)
        for call_id in ["c001", "c002", "c003", "c004", "c005", "c006", "c007", "c008"]:
            self.assertIn("#" + call_id, out)

    def test_ascii_style_is_pure_ascii(self):
        render_text(self.result, style="ascii").encode("ascii")  # must not raise

    def test_unicode_style_uses_box_drawing(self):
        self.assertIn("└──", render_text(self.result, style="unicode"))

    def test_unknown_style_rejected(self):
        with self.assertRaises(ValueError):
            render_text(self.result, style="emoji")

    def test_metrics_can_be_suppressed(self):
        self.assertNotIn("summary", render_text(self.result, with_metrics=False))

    def test_truncation_is_announced(self):
        records = [record("root", 60, 10, 0, 2)]
        records += [record(f"h{i:02d}", 100 + i, 60, -6 - i * 0.1, -3) for i in range(6)]
        result = build_trees(source_for(records), up_params(
            phone_numbers_expansion=[number(10)], fan_out_limit=2))
        self.assertIn("truncated", render_text(result))


class TestJson(RenderBase):
    def test_round_trips(self):
        payload = json.loads(render_json(self.result))
        self.assertEqual(len(payload["forests"]), 1)
        self.assertEqual(len(payload["forests"][0]["trees"]), 2)

    def test_meta_present(self):
        meta = json.loads(render_json(self.result))["meta"]
        self.assertEqual(meta["direction"], "up")
        self.assertEqual(meta["window"], 300)

    def test_metrics_included(self):
        payload = json.loads(render_json(self.result))
        self.assertEqual(payload["metrics"]["calls"], 8)

    def test_nesting_preserved(self):
        trees = json.loads(render_json(self.result))["forests"][0]["trees"]
        root = next(t for t in trees if t["call_id"] == "c001")
        self.assertEqual([c["call_id"] for c in root["children"]], ["c003", "c004"])


class TestCsv(RenderBase):
    def rows(self):
        return list(csv.DictReader(io.StringIO(render_csv(self.result))))

    def test_one_row_per_call(self):
        self.assertEqual(len(self.rows()), 8)

    def test_parent_pointers(self):
        by_id = {r["call_id"]: r for r in self.rows()}
        self.assertEqual(by_id["c001"]["parent_call_id"], "")
        self.assertEqual(by_id["c003"]["parent_call_id"], "c001")
        self.assertEqual(by_id["c008"]["parent_call_id"], "c006")

    def test_layers_recorded(self):
        by_id = {r["call_id"]: r for r in self.rows()}
        self.assertEqual(by_id["c001"]["layer"], "0")
        self.assertEqual(by_id["c008"]["layer"], "3")


class TestDot(RenderBase):
    def test_is_a_digraph(self):
        out = render_dot(self.result)
        self.assertTrue(out.startswith("digraph call_trees {"))
        self.assertTrue(out.rstrip().endswith("}"))

    def test_edges_present(self):
        self.assertIn('"c001" -> "c003";', render_dot(self.result))


class TestHtml(RenderBase):
    def setUp(self):
        super().setUp()
        self.html = render_html(self.result)

    def test_is_self_contained(self):
        """A locked-down environment cannot reach a CDN, so nothing may be remote."""
        for pattern in [r'src\s*=\s*"https?://', r'href\s*=\s*"https?://',
                        r"@import", r"fonts\.googleapis"]:
            self.assertIsNone(re.search(pattern, self.html), f"external ref: {pattern}")

    def test_viewer_inlined(self):
        self.assertIn("renderViewer", self.html)
        self.assertNotIn("/*__VIEWER__*/", self.html)

    def test_data_inlined(self):
        self.assertNotIn("/*__DATA__*/", self.html)
        self.assertIn("c001", self.html)

    def test_title_substituted(self):
        self.assertNotIn("__TITLE__", render_html(self.result, title="Case 42"))
        self.assertIn("Case 42", render_html(self.result, title="Case 42"))

    def test_script_close_is_escaped(self):
        """Data containing </script> must not break out of the tag."""
        records = [record("a", 2, 1, 0, 2)]
        records[0]["call_id"] = "</script><b>x"
        result = build_trees(source_for(records), up_params())
        self.assertNotIn("</script><b>x", render_html(result))


class TestMetrics(RenderBase):
    def test_counts(self):
        m = measure(self.result)
        self.assertEqual(m.calls, 8)
        self.assertEqual(m.trees, 2)
        self.assertEqual(m.depth, 4)
        self.assertEqual(m.seeds, 1)

    def test_per_layer(self):
        self.assertEqual(measure(self.result).per_layer, {0: 2, 1: 3, 2: 2, 3: 1})

    def test_unique_numbers(self):
        self.assertEqual(measure(self.result).unique_numbers, 9)

    def test_delays_measured(self):
        m = measure(self.result)
        self.assertIsNotNone(m.median_delay_seconds)
        self.assertGreaterEqual(m.max_delay_seconds, 0)

    def test_hubs_ranked(self):
        hubs = measure(self.result).hubs
        self.assertTrue(hubs)
        self.assertGreaterEqual(hubs[0][1], hubs[-1][1])

    def test_empty_forest_is_safe(self):
        empty = build_trees(source_for(), up_params(
            phone_numbers_expansion=["+99999999999"]))
        m = measure(empty)
        self.assertEqual(m.calls, 0)
        self.assertEqual(m.depth, 0)


if __name__ == "__main__":
    unittest.main()
