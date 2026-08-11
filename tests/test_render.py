"""Renderers and metrics."""

from __future__ import annotations

import csv
import io
import json
import re
import unittest

from calltrees import build_trees, measure
from calltrees.render import render_csv, render_dot, render_html, render_json, render_text
from calltrees.render.html import VIEWER

from .fixtures import at, number, record, source_for, up_params


class RenderBase(unittest.TestCase):
    def setUp(self):
        self.result = build_trees(source_for(), up_params())


class TestOptionalIdentifications(unittest.TestCase):
    """caller_name/receiver_name carry an optional identification: present, it
    leads and the number follows in brackets; absent, the bare phone number is
    shown -- never a stray '()' or a blank where a party should be.
    Identifications are per-record, so the same number can carry one on one
    call and not another."""

    def setUp(self):
        # Two calls into the sink. 'named' identifies both parties; 'anon'
        # identifies neither -- including the sink, which 'named' did identify,
        # proving the fallback is per-record and not per-number.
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

    def test_parsed_identifications_default_to_empty(self):
        self.assertEqual(self._node("named").call.caller_name, "Ada Lovelace")
        self.assertEqual(self._node("anon").call.caller_name, "")
        self.assertEqual(self._node("anon").call.receiver_name, "")

    def test_as_dict_carries_identifications(self):
        self.assertEqual(self._node("named").call.as_dict()["caller_name"], "Ada Lovelace")
        self.assertEqual(self._node("anon").call.as_dict()["caller_name"], "")

    def test_text_leads_with_the_identification_and_falls_back_to_the_number(self):
        lines = render_text(self.result).splitlines()
        named = next(x for x in lines if "#named" in x)
        anon = next(x for x in lines if "#anon" in x)
        # identification first, number in brackets after it
        self.assertIn(f"Ada Lovelace ({number(2)})", named)
        self.assertIn(f"Grace Hopper ({number(1)})", named)
        # the unidentified call shows bare numbers, with no brackets at all
        self.assertIn(number(3), anon)
        self.assertNotIn("(", anon.split("[", 1)[0])  # nothing before the [time] bracket

    def test_dot_leads_with_the_identification(self):
        self.assertIn(f"Ada Lovelace ({number(2)})", render_dot(self.result))

    def test_csv_column_empty_when_unidentified(self):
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
        self.assertEqual(len(payload["forests"][0]["trees"]), 1)

    def test_meta_present(self):
        meta = json.loads(render_json(self.result))["meta"]
        self.assertEqual(meta["direction"], "up")
        self.assertEqual(meta["window"], 300)

    def test_metrics_included(self):
        payload = json.loads(render_json(self.result))
        self.assertEqual(payload["metrics"]["calls"], 8)

    def test_nesting_preserved(self):
        trees = json.loads(render_json(self.result))["forests"][0]["trees"]
        roots = trees[0]["roots"]
        root = next(r for r in roots if r["call_id"] == "c001")
        self.assertEqual([c["call_id"] for c in root["children"]], ["c003", "c004"])

    def test_tree_carries_its_shape(self):
        tree = json.loads(render_json(self.result))["forests"][0]["trees"][0]
        self.assertEqual([r["call_id"] for r in tree["roots"]], ["c002", "c001"])
        self.assertEqual(tree["root_count"], 2)
        self.assertEqual(tree["calls"], 8)
        self.assertEqual(tree["layers"], 3)
        self.assertEqual(tree["width"], 3)
        self.assertEqual(tree["cross_links"], 0)

    def test_nodes_carry_the_duplicate_fields(self):
        root = json.loads(render_json(self.result))["forests"][0]["trees"][0]["roots"][0]
        self.assertEqual(root["repeat_index"], 1)
        self.assertEqual(root["repeat_count"], 1)
        self.assertEqual(root["also_links_to"], [])

    def test_meta_reports_merging(self):
        meta = json.loads(render_json(self.result))["meta"]
        self.assertEqual(meta["roots_merged"], 1)
        self.assertEqual(meta["cross_links"], 0)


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


class TestDuplicateNotes(unittest.TestCase):
    """How the renderers say "you are seeing this pair, or this call, again".

    Two things need saying and neither may be said by repeating a call: a pair
    that spoke several times in one tree, and a call that more than one parent
    links to. Both get a note instead.
    """

    def setUp(self):
        # 'e' hangs off both 'c' and 'd'; 2 -> 1 happens twice.
        self.result = build_trees(source_for([
            record("a", 2, 1, 0, 2),
            record("a2", 2, 1, -1, 0),
            record("b", 3, 1, 0, 2),
            record("c", 4, 2, -5, -4),
            record("d", 4, 3, -5, -4),
            record("e", 9, 4, -10, -9),
        ], minimal_call_length=0), up_params(minimal_call_length=0))

    def test_text_marks_a_repeated_pair(self):
        out = render_text(self.result, with_metrics=False)
        self.assertIn("[repeat 1/2]", out)
        self.assertIn("[repeat 2/2]", out)

    def test_text_names_the_extra_link_instead_of_repeating_the_call(self):
        out = render_text(self.result, with_metrics=False)
        self.assertIn("also links to #e (already in this tree)", out)
        self.assertEqual(out.count("#e "), 1)   # the call itself, once

    def test_text_captions_each_tree(self):
        out = render_text(self.result, with_metrics=False)
        self.assertIn("--- tree 1:", out)
        self.assertIn("3 root call(s)", out)
        self.assertIn("cross link(s)", out)

    def test_csv_carries_the_notes(self):
        rows = {r["call_id"]: r
                for r in csv.DictReader(io.StringIO(render_csv(self.result)))}
        self.assertEqual(len(rows), 6)                    # one row per call, no more
        self.assertEqual(rows["a2"]["repeat_index"], "1")
        self.assertEqual(rows["a"]["repeat_index"], "2")
        self.assertEqual(rows["a"]["repeat_count"], "2")
        self.assertEqual(rows["d"]["also_links_to"], "e")
        self.assertEqual(rows["c"]["also_links_to"], "")

    def test_dot_draws_the_extra_link_without_a_second_node(self):
        out = render_dot(self.result)
        self.assertEqual(out.count('"e" [label='), 1)
        self.assertIn('"c" -> "e";', out)
        self.assertIn('"d" -> "e" [style=dashed, constraint=false];', out)

    def test_dot_clusters_each_tree(self):
        self.assertIn("subgraph cluster_0 {", render_dot(self.result))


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

    def test_no_placeholder_survives(self):
        """Every marker the template carries is filled in, in every language."""
        for lang in ("en", "he"):
            page = render_html(self.result, lang=lang)
            for mark in ("__TITLE__", "__LANG__", "__DIR__"):
                self.assertNotIn(mark, page, f"{mark} left in the {lang} page")

    def test_english_is_the_default(self):
        self.assertIn('<html lang="en" dir="ltr">', self.html)
        self.assertIn("<title>Call trees</title>", self.html)

    def test_hebrew_page_is_rtl(self):
        """Direction follows the language: nothing can ask for Hebrew and get LTR."""
        page = render_html(self.result, lang="he")
        self.assertIn('<html lang="he" dir="rtl">', page)
        self.assertIn("עצי שיחות", page)
        # The language reaches the viewer, which writes its own labels.
        self.assertIn('document.getElementById("app"), "he"', page)

    def test_unknown_language_falls_back_to_english(self):
        page = render_html(self.result, lang="klingon")
        self.assertIn('<html lang="en" dir="ltr">', page)

    def test_title_overrides_the_language_default(self):
        page = render_html(self.result, title="Case 42", lang="he")
        self.assertIn("Case 42", page)
        self.assertIn('dir="rtl"', page)

    def test_viewer_carries_both_dictionaries(self):
        """One page, one viewer -- the strings for a language are not fetched."""
        self.assertIn('"empty.noCalls"', self.html)
        self.assertIn("אין שיחות בטווח הזמן הזה.", self.html)

    def test_script_close_is_escaped(self):
        """Data containing </script> must not break out of the tag."""
        records = [record("a", 2, 1, 0, 2)]
        records[0]["call_id"] = "</script><b>x"
        result = build_trees(source_for(records), up_params())
        self.assertNotIn("</script><b>x", render_html(result))


class TestViewerStrings(unittest.TestCase):
    """The viewer's own dictionaries, checked without a DOM.

    A missing translation does not fail loudly -- T() falls back to English --
    so a Hebrew page would quietly come out half in English. These read the
    asset as text and pin the two failure modes that fallback hides: a key in
    one language and not the other, and a key the code asks for that no
    language defines.
    """

    KEY = re.compile(r'^\s+"([\w.]+)":', re.MULTILINE)
    USED = re.compile(r'\bT\(\s*"([\w.]+)"')
    PLURAL = re.compile(r'\bplural\(\s*"([\w.]+)"')

    @classmethod
    def setUpClass(cls):
        cls.source = VIEWER.read_text(encoding="utf-8")
        table = cls.source[cls.source.index("var STRINGS = {"):]
        table = table[:table.index("\n  };")]
        # Each language is a block at one indent level inside the table.
        cls.langs = {}
        for name in ("en", "he"):
            block = table[table.index(f"\n    {name}: {{"):]
            block = block[:block.index("\n    }")]
            cls.langs[name] = {m.group(1) for m in cls.KEY.finditer(block)}
        # Everything outside the table is code that may ask for a key.
        cls.code = cls.source[:cls.source.index("var STRINGS = {")] + \
            cls.source[cls.source.index("// Set once, by renderViewer"):]

    def test_both_languages_are_complete(self):
        english, hebrew = self.langs["en"], self.langs["he"]
        self.assertTrue(english, "no English keys were found -- the parse is wrong")
        self.assertEqual(english - hebrew, set(), "untranslated keys")
        self.assertEqual(hebrew - english, set(), "Hebrew keys with no English original")

    def test_every_key_the_code_asks_for_exists(self):
        wanted = {m.group(1) for m in self.USED.finditer(self.code)}
        for stem in (m.group(1) for m in self.PLURAL.finditer(self.code)):
            wanted.update({stem + ".one", stem + ".other"})
        self.assertTrue(wanted, "no lookups were found -- the parse is wrong")
        self.assertEqual(wanted - self.langs["en"], set(), "keys with no string")

    def test_direction_travels_with_the_language(self):
        """Nothing can select Hebrew and get an LTR viewer."""
        self.assertIn('"dir": "ltr"', self.source)
        self.assertIn('"dir": "rtl"', self.source)
        for name in ("en", "he"):
            self.assertIn("dir", self.langs[name])


class TestMetrics(RenderBase):
    def test_counts(self):
        m = measure(self.result)
        self.assertEqual(m.calls, 8)
        self.assertEqual(m.trees, 1)
        self.assertEqual(m.roots, 2)
        self.assertEqual(m.depth, 4)
        self.assertEqual(m.seeds, 1)

    def test_merge_and_repeat_counted(self):
        m = measure(self.result)
        self.assertEqual(m.roots_merged, 1)
        self.assertEqual(m.cross_links, 0)
        self.assertEqual(m.repeated_calls, 0)
        self.assertIn("roots merged     1", "\n".join(m.lines()))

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
