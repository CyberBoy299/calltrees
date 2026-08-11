"""Tree scoring: the planning, the fold, the config, and the client.

Split the way the feature is. `plan_scoring` and `apply_scores` are pure and
pinned exactly; the config loader is pinned exactly; the client is exercised
through a stubbed transport, so nothing here reaches the network.

The sharpest tests are the ones about identity rather than arithmetic. The
service answers about call ids, and a call id is not a position in the forest:
the same call can sit under two seeds, and the service can answer about ids
that are in no tree at all. Getting the arithmetic right on a fold that
attached the numbers to the wrong trees would be worse than useless.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from calltrees import ConfigError, build_trees
from calltrees.engine.scores import (
    ScoreReport,
    aggregate_scores,
    apply_scores,
    plan_scoring,
    tree_key,
)
from calltrees.scoring import (
    CallScorer,
    RequestShape,
    ResponseShape,
    ScoringConfig,
    ScoringConfigLoader,
    load_scoring_config_or_disable,
)
from calltrees.scoring.client import _fill, _numbers

from .fixtures import SINK, number, source_for, up_params


def _built(records=None, **overrides):
    return build_trees(source_for(records), up_params(**overrides))


class TestPlanScoring(unittest.TestCase):
    def setUp(self):
        self.result = _built()
        self.planned = plan_scoring(self.result)

    def test_every_call_in_the_forest_is_asked_about(self):
        walked = {node.call.call_id for node in self.result.walk()}
        self.assertEqual(set(self.planned), walked)

    def test_ids_are_distinct(self):
        self.assertEqual(len(self.planned), len(set(self.planned)))

    def test_order_is_stable_across_runs(self):
        """Two runs of one build must send the same batches, or a cap that
        truncates would truncate somewhere different each time."""
        self.assertEqual(self.planned, plan_scoring(_built()))

    def test_a_call_under_two_seeds_is_asked_about_once(self):
        # Both seeds reach c001, which is one call and one question.
        result = build_trees(
            source_for(),
            up_params(phone_numbers_expansion=[SINK, number(2)]),
        )
        planned = plan_scoring(result)
        self.assertEqual(len(planned), len(set(planned)))
        walked = [n.call.call_id for n in result.walk()]
        self.assertGreater(len(walked), len(planned),
                           "fixture no longer shares a call between the seeds")


class TestApplyScores(unittest.TestCase):
    """The fold, which is where a flat answer becomes per-tree numbers."""

    def setUp(self):
        self.result = _built()
        self.calls = plan_scoring(self.result)

    def test_a_tree_takes_the_max_of_its_calls_by_default(self):
        scores = dict.fromkeys(self.calls, 10.0)
        scores[self.calls[0]] = 90.0
        report = apply_scores(self.result, scores)
        top = next(t for t in report.trees if t.score == 90.0)
        self.assertEqual(top.score, 90.0)

    def test_mean_and_sum_are_available(self):
        self.assertEqual(aggregate_scores([10.0, 20.0, 30.0], "mean"), 20.0)
        self.assertEqual(aggregate_scores([10.0, 20.0, 30.0], "sum"), 60.0)
        self.assertEqual(aggregate_scores([10.0, 20.0, 30.0], "max"), 30.0)

    def test_an_unknown_aggregate_falls_back_rather_than_raising(self):
        report = apply_scores(self.result, {}, aggregate="median")
        self.assertEqual(report.aggregate, "max")

    def test_a_tree_with_no_scored_call_is_none_not_zero(self):
        """Unscored is a question the service did not answer. Zero is an
        answer it gave. Rendering them the same way would rank a tree nobody
        judged alongside one judged and found dull."""
        report = apply_scores(self.result, {})
        self.assertTrue(all(tree.score is None for tree in report.trees))
        self.assertEqual(report.scored_trees, 0)

    def test_zero_is_kept_as_a_real_score(self):
        report = apply_scores(self.result, dict.fromkeys(self.calls, 0.0))
        self.assertTrue(all(tree.score == 0.0 for tree in report.trees))
        self.assertEqual(report.scored_trees, len(report.trees))

    def test_scores_for_calls_outside_the_forest_are_dropped_and_counted(self):
        scores = {self.calls[0]: 50.0, "not-in-this-forest": 99.0}
        report = apply_scores(self.result, scores)
        self.assertEqual(report.unknown_ids, 1)
        self.assertNotIn("not-in-this-forest", report.calls)
        self.assertTrue(all((tree.score or 0) <= 50.0 for tree in report.trees))

    def test_a_call_in_two_trees_scores_both(self):
        """The heart of it: the answer is flat and knows nothing about trees,
        so one score has to reach every position its call occupies."""
        result = build_trees(
            source_for(),
            up_params(phone_numbers_expansion=[SINK, number(2)]),
        )
        shared = [
            call_id
            for call_id in plan_scoring(result)
            if sum(
                1
                for forest in result.forests
                for tree in forest.trees
                for node in tree.walk()
                if node.call.call_id == call_id
            ) > 1
        ]
        self.assertTrue(shared, "fixture no longer shares a call between seeds")

        report = apply_scores(result, {shared[0]: 77.0})
        scored = [tree for tree in report.trees if tree.score is not None]
        self.assertGreater(len(scored), 1, "the shared score reached only one tree")
        self.assertTrue(all(tree.score == 77.0 for tree in scored))

    def test_coverage_reports_how_much_of_the_tree_was_scored(self):
        report = apply_scores(self.result, {self.calls[0]: 42.0})
        scored = next(t for t in report.trees if t.score is not None)
        self.assertEqual(scored.scored_calls, 1)
        self.assertGreater(scored.total_calls, 0)
        self.assertAlmostEqual(
            scored.coverage, 1 / scored.total_calls, places=9
        )

    def test_tree_keys_are_unique_and_positional(self):
        report = apply_scores(self.result, {})
        keys = [tree.key for tree in report.trees]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(keys[0], tree_key(0, 1))


class TestBuildResultCarriesScores(unittest.TestCase):
    def setUp(self):
        self.result = _built()

    def test_absent_by_default_so_the_payload_is_unchanged(self):
        self.assertIsNone(self.result.scores)
        self.assertNotIn("scores", self.result.as_dict())

    def test_present_once_attached(self):
        self.result.scores = apply_scores(self.result, {})
        payload = self.result.as_dict()["scores"]
        self.assertEqual(payload["aggregate"], "max")
        self.assertEqual(payload["scale"], {"min": 0.0, "max": 100.0})
        self.assertEqual(len(payload["trees"]), self.result.tree_count())


class TestScoringConfig(unittest.TestCase):
    def test_a_missing_file_disables_the_feature(self):
        config = ScoringConfigLoader().load("config/definitely-not-here.json")
        self.assertFalse(config.enabled)

    def test_the_shipped_example_is_valid(self):
        config = ScoringConfigLoader().load("config/scoring.example.json")
        self.assertTrue(config.enabled)
        self.assertEqual(config.aggregate, "max")
        self.assertEqual(config.response.list_key, "results")

    def test_the_shipped_example_needs_no_environment(self):
        """An example that needs a secret set before it will parse is not an
        example. Pinned so nobody puts a ${VAR} back into it."""
        ScoringConfigLoader().load("config/scoring.example.json")

    def test_comments_are_stripped_at_every_depth(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "scoring.json"
            path.write_text(json.dumps({
                "_comment": "top level",
                "enabled": True,
                "url": "http://x/score",
                "request": {"_comment_x": "nested", "ids_key": "ids"},
                "response": {"_comment_y": ["also", "nested"], "list_key": ""},
            }), encoding="utf-8")
            config = ScoringConfigLoader().load(path)
        self.assertEqual(config.request.ids_key, "ids")
        self.assertEqual(config.response.list_key, "")

    def test_an_unknown_key_is_an_error(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "scoring.json"
            path.write_text(json.dumps({"enabled": True, "url": "u", "nope": 1}),
                            encoding="utf-8")
            with self.assertRaises(ConfigError):
                ScoringConfigLoader().load(path)

    def test_an_unknown_aggregate_is_an_error(self):
        with self.assertRaises(ConfigError):
            ScoringConfig(enabled=True, url="u", aggregate="median").validate()

    def test_an_inverted_scale_is_an_error(self):
        with self.assertRaises(ConfigError):
            ScoringConfig(enabled=True, url="u", scale_min=100,
                          scale_max=0).validate()

    def test_enabled_without_a_url_is_an_error(self):
        with self.assertRaises(ConfigError):
            ScoringConfig(enabled=True).validate()

    def test_a_broken_file_disables_the_feature_it_does_not_raise(self):
        """The deliberate departure from the registry's rule: this can only
        cost you the scores, so it must only cost you the scores."""
        with TemporaryDirectory() as folder:
            path = Path(folder) / "scoring.json"
            path.write_text("{ not json", encoding="utf-8")
            config = load_scoring_config_or_disable(path)
        self.assertFalse(config.enabled)


class StubTransport:
    """Stands in for the HTTP round trip, recording every body sent."""

    def __init__(self, answer, fail: Exception | None = None):
        self.answer = answer
        self.fail = fail
        self.sent: list[dict] = []

    def __call__(self, payload):
        self.sent.append(payload)
        if self.fail is not None:
            raise self.fail
        return self.answer


def _scorer(answer, **config_kw) -> tuple[CallScorer, StubTransport]:
    defaults = {"enabled": True, "url": "http://scoring.test/score"}
    defaults.update(config_kw)
    scorer = CallScorer(ScoringConfig(**defaults))
    transport = StubTransport(answer)
    scorer._post = transport  # noqa: SLF001 -- the seam this test exists to use
    return scorer, transport


class TestScorerSwitches(unittest.TestCase):
    def test_disabled_config_reports_unavailable(self):
        self.assertFalse(CallScorer(ScoringConfig(enabled=False)).available())

    def test_enabled_without_a_url_reports_unavailable(self):
        self.assertFalse(CallScorer(ScoringConfig(enabled=True)).available())

    def test_an_unconfigured_scorer_explains_itself(self):
        fetched = CallScorer(ScoringConfig()).score(["a"])
        self.assertIn("not configured", fetched.error)
        self.assertEqual(fetched.scores, {})

    def test_nothing_to_score_is_not_an_error(self):
        self.assertEqual(CallScorer(ScoringConfig()).score([]).scores, {})


class TestResponseShapes(unittest.TestCase):
    def test_list_of_objects(self):
        scorer, _ = _scorer({"results": [
            {"call_id": "a", "score": 90},
            {"call_id": "b", "score": 12.5},
        ]})
        self.assertEqual(scorer.score(["a", "b"]).scores, {"a": 90.0, "b": 12.5})

    def test_bare_map_of_id_to_score(self):
        scorer, _ = _scorer({"a": 90, "b": 12},
                            response=ResponseShape(list_key=""))
        self.assertEqual(scorer.score(["a", "b"]).scores, {"a": 90.0, "b": 12.0})

    def test_dotted_path_walks_a_nested_response(self):
        scorer, _ = _scorer(
            {"data": {"scores": [{"call_id": "a", "score": 5}]}},
            response=ResponseShape(list_key="data.scores"),
        )
        self.assertEqual(scorer.score(["a"]).scores, {"a": 5.0})

    def test_a_missing_list_key_is_a_clear_error_not_a_crash(self):
        scorer, _ = _scorer({"nothing_here": []})
        fetched = scorer.score(["a"])
        self.assertEqual(fetched.scores, {})
        self.assertIn("results", fetched.error)

    def test_a_null_score_is_not_zero(self):
        """"No opinion about this call" and "this call scores zero" are
        different answers and must not collapse into one."""
        scorer, _ = _scorer({"results": [
            {"call_id": "a", "score": None},
            {"call_id": "b", "score": 0},
        ]})
        scores = scorer.score(["a", "b"]).scores
        self.assertNotIn("a", scores)
        self.assertEqual(scores["b"], 0.0)

    def test_booleans_are_not_scores(self):
        self.assertEqual(_numbers([("a", True), ("b", 3)]), {"b": 3.0})


class TestRequestShaping(unittest.TestCase):
    def test_flat_body_uses_the_configured_key(self):
        scorer, transport = _scorer({"results": []},
                                    request=RequestShape(ids_key="ids"))
        scorer.score(["a", "b"])
        self.assertEqual(transport.sent, [{"ids": ["a", "b"]}])

    def test_template_nests_the_batch_where_it_is_placed(self):
        scorer, transport = _scorer(
            {"results": []},
            request=RequestShape(body_template={
                "query": {"ids": "{{call_ids}}"}, "features": False,
            }),
        )
        scorer.score(["a"])
        self.assertEqual(
            transport.sent, [{"query": {"ids": ["a"]}, "features": False}])

    def test_fill_leaves_other_strings_alone(self):
        self.assertEqual(
            _fill({"a": "{{call_ids}}", "b": "literal"}, ["x"]),
            {"a": ["x"], "b": "literal"},
        )

    def test_calls_are_batched(self):
        scorer, transport = _scorer({"results": []}, batch_size=2)
        scorer.score(["a", "b", "c", "d", "e"])
        self.assertEqual([len(body["call_ids"]) for body in transport.sent],
                         [2, 2, 1])

    def test_the_cap_truncates_and_says_so(self):
        scorer, transport = _scorer({"results": []}, max_calls=2)
        fetched = scorer.score(["a", "b", "c", "d"])
        self.assertEqual(fetched.truncated, 2)
        self.assertEqual(transport.sent, [{"call_ids": ["a", "b"]}])


class TestScorerIsolatesFailure(unittest.TestCase):
    """A scoring service that fails costs the colours, never the trees."""

    def test_a_transport_failure_is_reported_not_raised(self):
        scorer = CallScorer(ScoringConfig(enabled=True, url="http://x/score"))
        scorer._post = StubTransport(None, fail=RuntimeError("connection refused"))  # noqa: SLF001
        fetched = scorer.score(["a"])
        self.assertEqual(fetched.scores, {})
        self.assertIn("connection refused", fetched.error)

    def test_one_bad_batch_keeps_the_good_ones(self):
        scorer = CallScorer(
            ScoringConfig(enabled=True, url="http://x/score", batch_size=1))
        calls = iter([
            {"results": [{"call_id": "a", "score": 1}]},
            RuntimeError("boom"),
            {"results": [{"call_id": "c", "score": 3}]},
        ])

        def transport(payload):
            answer = next(calls)
            if isinstance(answer, Exception):
                raise answer
            return answer

        scorer._post = transport  # noqa: SLF001
        fetched = scorer.score(["a", "b", "c"])
        self.assertEqual(fetched.scores, {"a": 1.0, "c": 3.0})
        self.assertIn("1 batch(es) failed", fetched.error)

    def test_ids_not_asked_for_are_dropped_by_the_client_too(self):
        """Belt and braces with apply_scores: a shared endpoint answering a
        wider question must not reach the fold at all."""
        scorer, _ = _scorer({"results": [
            {"call_id": "a", "score": 1},
            {"call_id": "somebody-elses-call", "score": 99},
        ]})
        self.assertEqual(scorer.score(["a"]).scores, {"a": 1.0})


class TestEndToEndFold(unittest.TestCase):
    """The path the service takes: plan -> fetch -> fold, with a stub in the
    middle and a real forest at both ends."""

    def test_a_forest_comes_out_ranked(self):
        result = _built()
        planned = plan_scoring(result)
        # Score the first call high and everything else low, so exactly one
        # tree should come out on top under "max".
        answer = {"results": [
            {"call_id": call_id, "score": 90 if index == 0 else 10}
            for index, call_id in enumerate(planned)
        ]}
        scorer, _ = _scorer(answer)
        fetched = scorer.score(planned)
        report = apply_scores(result, fetched.scores)

        ranked = sorted(
            (t for t in report.trees if t.score is not None),
            key=lambda t: t.score, reverse=True,
        )
        self.assertEqual(ranked[0].score, 90.0)
        self.assertEqual(report.unknown_ids, 0)
        self.assertEqual(report.missing_ids, 0)
        self.assertIsInstance(report, ScoreReport)


class TestScoresReachTheViewer(unittest.TestCase):
    """The HTML page is where the ranking and the colours actually happen, so
    the payload has to arrive there -- and has to stay absent when unasked."""

    def setUp(self):
        from calltrees.render import render_html
        self.render_html = render_html
        self.result = _built()

    def test_absent_when_the_build_was_not_scored(self):
        self.assertNotIn('"scores"', self.render_html(self.result))

    def test_present_and_self_contained_once_scored(self):
        planned = plan_scoring(self.result)
        self.result.scores = apply_scores(
            self.result, {planned[0]: 88.0}, scale_min=0, scale_max=100)
        page = self.render_html(self.result)
        self.assertIn('"scores"', page)
        self.assertIn('"aggregate"', page)
        self.assertIn("88", page)
        # The scale travels with the scores, because the gradient's ends are
        # the configured range and not this build's own spread.
        self.assertIn('"scale"', page)


class TestHealthAdvertisesScoring(unittest.TestCase):
    def test_the_feature_flag_is_reported(self):
        from fastapi.testclient import TestClient

        from calltrees.app import create_app
        from calltrees.settings import Settings

        with TemporaryDirectory() as folder:
            registry = Path(folder) / "providers.json"
            registry.write_text(json.dumps({"providers": {}}), encoding="utf-8")
            settings = Settings(
                registry_path=str(registry),
                llm_config_path=str(Path(folder) / "llm.json"),
                scoring_config_path=str(Path(folder) / "scoring.json"),
                frontend_dir=str(Path(folder) / "no-ui"),
            )
            with TestClient(create_app(settings)) as client:
                features = client.get("/api/health").json()["features"]

        # No scoring.json in that folder, so the feature is off but named --
        # a client can tell "not configured" from "this build has no scores".
        self.assertIn("scores", features)
        self.assertFalse(features["scores"])


if __name__ == "__main__":
    unittest.main()
