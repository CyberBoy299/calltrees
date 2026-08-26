"""Layer summaries: the grouping, the config, and the switches.

Split the way the feature is: `plan_hops` is pure and pinned exactly, the
config loader is pinned exactly, and the summariser itself is exercised through
a stub -- these tests never reach the network and never need the optional
`anthropic` package installed.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from calltrees import ConfigError, build_trees
from calltrees.engine.summary import MAX_PARTIES, HopGroup, Party, plan_hops
from calltrees.llm import (
    HopSummarizer,
    LlmConfig,
    LlmConfigLoader,
    SummaryResult,
    load_llm_config_or_disable,
)

from .fixtures import example, number, record, source_for, up_params


def _down_params(**overrides):
    """up_params, pointed the other way. TreeParams is frozen, so this goes
    through the constructor rather than mutating."""
    overrides.setdefault("is_tree_up", False)
    return up_params(**overrides)


class TestPlanHops(unittest.TestCase):
    """One sentence per hop, not per layer.

    A layer holds calls from several different parties; a sentence about "who
    X called" is only true of one of them. These pin that split, and that a
    tree's root calls count as the seed's own hop.
    """

    def setUp(self):
        # A -> sink, B -> sink at layer 0; C -> A and D -> A at layer 1.
        # Up-tree, so the party being expanded is each call's caller.
        records = [
            record("r1", 2, 1, 0, 2),
            record("r2", 3, 1, 0, 2),
            record("c1", 4, 2, -6, -3),
            record("c2", 5, 2, -6, -3),
        ]
        self.result = build_trees(
            source_for(records), up_params(phone_numbers_expansion=[number(1)]))
        self.hops = plan_hops(self.result)
        self.by_layer = {}
        for hop in self.hops:
            self.by_layer.setdefault(hop.layer, []).append(hop)

    def test_roots_are_the_seeds_own_hop(self):
        layer0 = self.by_layer[0]
        self.assertEqual(len(layer0), 1)
        self.assertEqual(layer0[0].party.number, number(1))
        self.assertEqual(
            sorted(p.number for p in layer0[0].reached), [number(2), number(3)])

    def test_one_hop_per_expanding_party_not_per_layer(self):
        """Layer 1 belongs to one caller here; a second caller would be a
        second hop, never a merged sentence about both."""
        layer1 = self.by_layer[1]
        self.assertEqual(len(layer1), 1)
        self.assertEqual(layer1[0].party.number, number(2))
        self.assertEqual(
            sorted(p.number for p in layer1[0].reached), [number(4), number(5)])

    def test_leaves_produce_no_hop(self):
        """A call with no children expanded into nothing; there is nothing to
        say about it, and an empty sentence would be noise."""
        self.assertNotIn(2, self.by_layer)

    def test_keys_are_unique_and_locate_the_hop(self):
        keys = [hop.key for hop in self.hops]
        self.assertEqual(len(keys), len(set(keys)))
        for hop in self.hops:
            forest, tree, layer, party = hop.key.split(":", 3)
            self.assertEqual(int(layer), hop.layer)
            self.assertEqual(int(tree), hop.tree_index)
            self.assertEqual(party, hop.party.number)

    def test_up_tree_is_inbound(self):
        self.assertTrue(all(not hop.outbound for hop in self.hops))


class TestPlanHopsDirection(unittest.TestCase):
    def test_down_tree_expands_receivers_and_is_outbound(self):
        """Mirror image: down a tree the seed is the source, so the party is
        the receiver and the sentence reads 'X called ...'."""
        records = [
            record("r1", 1, 2, 0, 2),
            record("c1", 2, 3, 3, 5),
        ]
        result = build_trees(
            source_for(records), _down_params(phone_numbers_expansion=[number(1)]))
        hops = plan_hops(result)
        self.assertTrue(hops)
        self.assertTrue(all(hop.outbound for hop in hops))
        self.assertEqual(hops[0].party.number, number(1))
        self.assertEqual([p.number for p in hops[0].reached], [number(2)])


class TestPlanHopsShaping(unittest.TestCase):
    def test_identifications_travel_with_the_parties(self):
        records = [record("r1", 2, 1, 0, 2)]
        records[0]["caller_name"] = "Ben Osei, driver"
        result = build_trees(
            source_for(records), up_params(phone_numbers_expansion=[number(1)]))
        reached = plan_hops(result)[0].reached
        self.assertEqual(reached[0].identification, "Ben Osei, driver")

    def test_a_party_reached_twice_is_counted_once(self):
        """Two calls from the same number in one hop is one relationship --
        counting it twice would make 'called 3 drivers' wrong."""
        hop = HopGroup(key="0:1:1:x", seed="x", tree_index=1, layer=1,
                       outbound=True, party=Party("x"))
        from calltrees.engine.summary import _group

        built = _group(key="k", seed="x", tree_index=1, layer=1, outbound=True,
                       party=Party("x"),
                       reached=[Party("+1"), Party("+1"), Party("+2")])
        self.assertEqual([p.number for p in built.reached], ["+1", "+2"])
        self.assertEqual(built.omitted, 0)
        self.assertEqual(hop.omitted, 0)  # default stays 0

    def test_huge_hops_are_capped_and_the_remainder_counted(self):
        from calltrees.engine.summary import _group

        built = _group(key="k", seed="x", tree_index=1, layer=1, outbound=True,
                       party=Party("x"),
                       reached=[Party(f"+{i}") for i in range(MAX_PARTIES + 7)])
        self.assertEqual(len(built.reached), MAX_PARTIES)
        self.assertEqual(built.omitted, 7)


class TestBuildResultCarriesSummaries(unittest.TestCase):
    def setUp(self):
        self.result = build_trees(source_for(), up_params())

    def test_absent_by_default_so_the_payload_is_unchanged(self):
        self.assertEqual(self.result.summaries, {})
        self.assertNotIn("summaries", self.result.as_dict())

    def test_present_once_attached(self):
        self.result.summaries = {"0:1:0:+1": "X called two drivers."}
        self.assertEqual(
            self.result.as_dict()["summaries"], {"0:1:0:+1": "X called two drivers."})


class TestLlmConfig(unittest.TestCase):
    def test_a_missing_file_disables_the_feature(self):
        """The outermost switch: no config, no feature, no dependency."""
        config = LlmConfigLoader().load(example("definitely-not-here.json"))
        self.assertFalse(config.enabled)

    def test_loads_and_interpolates_env(self):
        import os

        os.environ["CALLTREES_TEST_LLM_KEY"] = "sk-test"
        try:
            with TemporaryDirectory() as tmp:
                path = Path(tmp) / "llm.json"
                path.write_text(json.dumps({
                    "enabled": True, "model": "claude-opus-5",
                    "api_key": "${CALLTREES_TEST_LLM_KEY}",
                }))
                config = LlmConfigLoader().load(path)
            self.assertTrue(config.enabled)
            self.assertEqual(config.api_key, "sk-test")
        finally:
            del os.environ["CALLTREES_TEST_LLM_KEY"]

    def test_a_missing_env_var_is_a_startup_error(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "llm.json"
            path.write_text(json.dumps({"api_key": "${CALLTREES_NOPE_NOT_SET}"}))
            with self.assertRaises(ConfigError):
                LlmConfigLoader().load(path)

    def test_unknown_keys_are_rejected(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "llm.json"
            path.write_text(json.dumps({"enabled": True, "modle": "typo"}))
            with self.assertRaises(ConfigError):
                LlmConfigLoader().load(path)

    def test_a_broken_config_disables_the_feature_instead_of_the_service(self):
        """The rule that separates this from the registry.

        providers.json is fatal on a bad file because the service cannot work
        without providers. llm.json must not be: an unset variable or a typo
        costs you the commentary, never the ability to build trees.
        """
        with TemporaryDirectory() as tmp:
            for name, body in [
                ("unset.json", '{"api_key": "${CALLTREES_DEFINITELY_NOT_SET}"}'),
                ("bad.json", "{not json at all"),
                ("typo.json", '{"enabled": true, "modle": "oops"}'),
                ("empty-model.json", '{"enabled": true, "model": ""}'),
            ]:
                path = Path(tmp) / name
                path.write_text(body)
                config = load_llm_config_or_disable(path)
                self.assertFalse(config.enabled, name)

    def test_the_shipped_example_needs_no_environment(self):
        """It is copied verbatim by anyone turning the feature on, so it must
        not require a variable to be set before the app will even start."""
        import os

        clean = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC")}
        saved = dict(os.environ)
        os.environ.clear()
        os.environ.update(clean)
        try:
            config = LlmConfigLoader().load(example("llm.example.json"))
            self.assertTrue(config.enabled)
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def test_the_shipped_example_is_valid(self):
        """It is the file users copy; a broken one fails at their startup."""
        config = LlmConfigLoader().load(example("llm.example.json"))
        self.assertTrue(config.enabled)
        self.assertEqual(config.model, "claude-opus-5")


class TestSummarizerSwitches(unittest.TestCase):
    def test_disabled_config_reports_unavailable(self):
        self.assertFalse(HopSummarizer(LlmConfig(enabled=False)).available())

    def test_summarizing_without_configuration_yields_an_error_not_an_exception(self):
        """The build is the product; a summary that cannot run must not raise."""
        hop = HopGroup(key="k", seed="x", tree_index=1, layer=0,
                       outbound=True, party=Party("x"))
        result = HopSummarizer(LlmConfig(enabled=False)).summarize([hop])
        self.assertEqual(result.sentences, {})
        self.assertTrue(result.error)

    def test_no_hops_is_not_an_error(self):
        self.assertEqual(HopSummarizer(LlmConfig()).summarize([]).sentences, {})

    def test_summary_result_round_trips(self):
        payload = SummaryResult({"k": "s"}, error="boom", truncated=3).as_dict()
        self.assertEqual(payload["sentences"], {"k": "s"})
        self.assertEqual(payload["truncated"], 3)


class TestBatchParsing(unittest.TestCase):
    """The model's reply is mapped by key, never by position.

    A sentence attached to the wrong hop would be a confident, wrong claim
    about who called whom, so a key that was not asked for is dropped.
    """

    class _Block:
        type = "text"

        def __init__(self, text):
            self.text = text

    class _Response:
        stop_reason = "end_turn"

        def __init__(self, text):
            self.content = [TestBatchParsing._Block(text)]

    class _Client:
        def __init__(self, text):
            self._text = text
            self.messages = self

        def create(self, **kwargs):
            self.kwargs = kwargs
            return TestBatchParsing._Response(self._text)

    def _hops(self):
        return [
            HopGroup(key="a", seed="s", tree_index=1, layer=0, outbound=True,
                     party=Party("+1"), reached=[Party("+2", "Ben, driver")]),
            HopGroup(key="b", seed="s", tree_index=1, layer=1, outbound=True,
                     party=Party("+2")),
        ]

    def test_keys_map_sentences_and_strangers_are_dropped(self):
        client = self._Client(json.dumps({"summaries": [
            {"key": "b", "sentence": "  second  "},
            {"key": "a", "sentence": "first"},
            {"key": "ghost", "sentence": "not a hop we asked about"},
        ]}))
        got = HopSummarizer(LlmConfig(enabled=True))._one_batch(client, self._hops())
        self.assertEqual(got, {"a": "first", "b": "second"})

    def test_a_refusal_is_raised_not_read_as_content(self):
        client = self._Client("{}")
        client.create = lambda **kw: type(
            "R", (), {"stop_reason": "refusal", "content": []})()
        with self.assertRaises(RuntimeError):
            HopSummarizer(LlmConfig(enabled=True))._one_batch(client, self._hops())

    def test_the_request_carries_the_configured_model_and_effort(self):
        client = self._Client(json.dumps({"summaries": []}))
        config = LlmConfig(enabled=True, model="claude-opus-5", effort="low")
        HopSummarizer(config)._one_batch(client, self._hops())
        self.assertEqual(client.kwargs["model"], "claude-opus-5")
        self.assertEqual(client.kwargs["output_config"]["effort"], "low")
        # Structured output, so a sentence can never land on the wrong hop.
        self.assertEqual(
            client.kwargs["output_config"]["format"]["type"], "json_schema")

    def test_identifications_reach_the_prompt(self):
        from calltrees.llm.summarizer import _prompt

        text = _prompt([HopGroup(key="a", seed="s", tree_index=1, layer=0,
                                 outbound=False, party=Party("+1"),
                                 reached=[Party("+2", "Ben Osei, taxi driver")])])
        self.assertIn("Ben Osei, taxi driver", text)
        self.assertIn("they called this party", text)  # up-tree wording
