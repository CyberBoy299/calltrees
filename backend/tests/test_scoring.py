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
    CallLogic,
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
from calltrees.scoring.client import _fill, _logics, _numbers, _reasons

from .fixtures import SINK, example, number, source_for, up_params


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

    def test_a_tree_takes_the_average_of_its_calls_by_default(self):
        """A tree is a body of evidence, and its number describes the body.
        One high call lifts the average without becoming it."""
        scores = dict.fromkeys(self.calls, 10.0)
        scores[self.calls[0]] = 90.0
        report = apply_scores(self.result, scores)
        scored = [t for t in report.trees if t.score is not None]
        self.assertTrue(scored)
        for tree in scored:
            expected = sum(
                scores[call_id] for call_id, _ in tree.contributors
            ) / tree.scored_calls
            self.assertAlmostEqual(tree.score, expected, places=9)
        # And the one holding the 90 is lifted above 10 without reaching it.
        top = max(scored, key=lambda t: t.score)
        self.assertGreater(top.score, 10.0)
        self.assertLess(top.score, 90.0)

    def test_max_and_sum_are_available(self):
        self.assertEqual(aggregate_scores([10.0, 20.0, 30.0], "mean"), 20.0)
        self.assertEqual(aggregate_scores([10.0, 20.0, 30.0], "sum"), 60.0)
        self.assertEqual(aggregate_scores([10.0, 20.0, 30.0], "max"), 30.0)

    def test_an_unknown_aggregate_falls_back_rather_than_raising(self):
        report = apply_scores(self.result, {}, aggregate="median")
        self.assertEqual(report.aggregate, "mean")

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


class TestThreeStatesNotTwo(unittest.TestCase):
    """A call with no number against it is in one of two quite different
    situations, and merging them loses the more urgent one: a service with no
    opinion is a fact about the call, a request that failed is a fault in the
    plumbing. A grey that covered both would turn an outage into a finding."""

    def setUp(self):
        self.result = _built()
        self.calls = plan_scoring(self.result)

    def test_unanswered_is_unscored(self):
        report = apply_scores(self.result, {})
        self.assertTrue(all(tree.state == "unscored" for tree in report.trees))
        self.assertEqual(report.failed_trees, 0)
        self.assertEqual(report.as_dict().get("failed"), None)

    def test_a_failed_request_marks_its_trees_as_errors(self):
        report = apply_scores(self.result, {}, failed=set(self.calls))
        self.assertTrue(all(tree.state == "error" for tree in report.trees))
        self.assertEqual(report.failed_trees, len(report.trees))
        self.assertEqual(sorted(report.as_dict()["failed"]), sorted(self.calls))

    def test_a_tree_with_a_number_is_scored_even_if_part_of_it_failed(self):
        """The number is real. Coverage is what says how much is behind it."""
        report = apply_scores(
            self.result, {self.calls[0]: 40.0}, failed={self.calls[1]}
        )
        scored = next(t for t in report.trees if t.score is not None)
        self.assertEqual(scored.state, "scored")
        self.assertEqual(scored.failed_calls, 1)

    def test_failed_ids_this_forest_does_not_hold_are_not_reported(self):
        report = apply_scores(self.result, {}, failed={"somewhere-else"})
        self.assertEqual(report.failed, [])

    def test_colours_default_and_are_overridable(self):
        self.assertEqual(apply_scores(self.result, {}).colors["error"], "#8e6bb1")
        report = apply_scores(self.result, {}, colors={"error": "#123456"})
        self.assertEqual(report.colors["error"], "#123456")
        # An override of one must not drop the other.
        self.assertIn("unscored", report.colors)

    def test_the_colours_reach_the_payload(self):
        report = apply_scores(self.result, {}, colors={"unscored": "#abcdef"})
        self.assertEqual(report.as_dict()["colors"]["unscored"], "#abcdef")


class TestReasons(unittest.TestCase):
    """Why a call scored what it did, when the service says."""

    def setUp(self):
        self.result = _built()
        self.calls = plan_scoring(self.result)

    def test_reasons_follow_their_scores(self):
        report = apply_scores(
            self.result, {self.calls[0]: 40.0},
            reasons={self.calls[0]: [{"label": "flagged number"}]},
        )
        self.assertEqual(report.reasons[self.calls[0]][0]["label"], "flagged number")

    def test_a_reason_for_a_call_with_no_score_is_dropped(self):
        """An explanation of a number that does not exist explains nothing."""
        report = apply_scores(
            self.result, {}, reasons={self.calls[0]: [{"label": "why"}]}
        )
        self.assertEqual(report.reasons, {})

    def test_a_reason_for_a_call_outside_the_forest_is_dropped(self):
        report = apply_scores(
            self.result, {self.calls[0]: 1.0},
            reasons={
                self.calls[0]: [{"label": "mine"}],
                "not-in-this-forest": [{"label": "somebody else's"}],
            },
        )
        self.assertEqual(list(report.reasons), [self.calls[0]])

    def test_absent_from_the_payload_when_there_are_none(self):
        self.assertNotIn("reasons", apply_scores(self.result, {}).as_dict())


class TestLogics(unittest.TestCase):
    """The named rules applied to a call, and what each one scored.

    The structured half of "why". Its sharpest property is the one that is
    easy to get wrong: a logic that fired WITHOUT a score of its own is a flag,
    not a zero, and a logic on a call the service returned no overall number
    for is still a fact about that call.
    """

    def setUp(self):
        self.result = _built()
        self.calls = plan_scoring(self.result)

    def test_logics_are_kept_for_calls_in_the_forest(self):
        report = apply_scores(
            self.result, {self.calls[0]: 40.0},
            logics={self.calls[0]: [CallLogic(name="night-hours", score=12.0)]},
        )
        self.assertEqual(report.logics[self.calls[0]][0].name, "night-hours")
        self.assertEqual(report.logics[self.calls[0]][0].score, 12.0)

    def test_a_logic_survives_a_call_with_no_score(self):
        """Unlike a reason, which explains a number: a rule that fired is a
        fact about the call whether or not anything folded it into one."""
        report = apply_scores(
            self.result, {},
            logics={self.calls[0]: [CallLogic(name="night-hours")]},
        )
        self.assertIn(self.calls[0], report.logics)
        self.assertEqual(report.calls, {})

    def test_logics_for_calls_outside_the_forest_are_dropped(self):
        report = apply_scores(
            self.result, {},
            logics={"not-in-this-forest": [CallLogic(name="x")]},
        )
        self.assertEqual(report.logics, {})

    def test_a_flag_has_no_score_rather_than_a_zero(self):
        self.assertIsNone(CallLogic(name="seed-adjacent").score)

    def test_absent_from_the_payload_when_there_are_none(self):
        self.assertNotIn("logics", apply_scores(self.result, {}).as_dict())

    def test_the_payload_shape(self):
        report = apply_scores(
            self.result, {},
            logics={self.calls[0]: [CallLogic(
                name="night-hours", score=12.0,
                fields=(("window", "20:00-08:00"),),
            )]},
        )
        payload = report.as_dict()["logics"][self.calls[0]][0]
        json.dumps(payload)   # must not raise
        self.assertEqual(payload, {
            "name": "night-hours", "score": 12.0,
            "fields": [{"label": "window", "value": "20:00-08:00"}],
        })


class TestLogicShapes(unittest.TestCase):
    """Three shapes, because three are what services actually send."""

    def setUp(self):
        self.shape = ResponseShape(logics_key="logics")

    def test_rows_with_a_name_and_a_score(self):
        rows = _logics([{"logic": "night-hours", "score": 12}], self.shape)
        self.assertEqual(rows[0].name, "night-hours")
        self.assertEqual(rows[0].score, 12.0)

    def test_a_bare_object_of_name_to_score(self):
        rows = _logics({"night-hours": 12, "flagged-peer": 40}, self.shape)
        self.assertEqual({row.name: row.score for row in rows},
                         {"night-hours": 12.0, "flagged-peer": 40.0})

    def test_names_alone_are_flags(self):
        rows = _logics(["night-hours", "flagged-peer"], self.shape)
        self.assertEqual([row.name for row in rows],
                         ["night-hours", "flagged-peer"])
        self.assertTrue(all(row.score is None for row in rows))

    def test_other_spellings_are_tried_after_the_configured_key(self):
        """A service already calling it `name`/`value` needs no config."""
        rows = _logics([{"name": "odd-hour", "value": 9}], self.shape)
        self.assertEqual(rows[0].name, "odd-hour")
        self.assertEqual(rows[0].score, 9.0)

    def test_everything_else_in_the_row_becomes_a_field(self):
        rows = _logics(
            [{"logic": "night-hours", "score": 12,
              "window": "20:00-08:00", "observed": "03:12"}],
            self.shape,
        )
        self.assertEqual(dict(rows[0].fields),
                         {"window": "20:00-08:00", "observed": "03:12"})

    def test_a_row_with_no_name_is_dropped(self):
        """A score with nothing to call it explains nothing."""
        self.assertEqual(_logics([{"score": 12}], self.shape), [])

    def test_nothing_is_nothing(self):
        for empty in (None, "", [], {}):
            self.assertEqual(_logics(empty, self.shape), [])

    def test_a_boolean_is_not_a_score(self):
        rows = _logics([{"logic": "flagged", "score": True}], self.shape)
        self.assertIsNone(rows[0].score)


class TestLogicsOnTheWire(unittest.TestCase):
    def test_they_are_read_when_the_config_names_them(self):
        scorer, _ = _scorer(
            {"results": [{"call_id": "a", "score": 9.0, "logics": [
                {"logic": "night-hours", "score": 4.0},
                {"logic": "seed-adjacent"},
            ]}]},
            response=ResponseShape(logics_key="logics"),
        )
        fetched = scorer.score(["a"])
        self.assertEqual([row.name for row in fetched.logics["a"]],
                         ["night-hours", "seed-adjacent"])
        self.assertIsNone(fetched.logics["a"][1].score)

    def test_no_logics_key_means_no_logics(self):
        scorer, _ = _scorer({"results": [
            {"call_id": "a", "score": 9.0, "logics": [{"logic": "x", "score": 1}]},
        ]})
        self.assertEqual(scorer.score(["a"]).logics, {})

    def test_logics_survive_a_row_with_no_score(self):
        scorer, _ = _scorer(
            {"results": [{"call_id": "a", "logics": [{"logic": "flagged"}]}]},
            response=ResponseShape(logics_key="logics"),
        )
        fetched = scorer.score(["a"])
        self.assertEqual(fetched.scores, {})
        self.assertIn("a", fetched.logics)

    def test_logics_for_ids_not_asked_about_are_dropped(self):
        scorer, _ = _scorer(
            {"results": [
                {"call_id": "a", "score": 1, "logics": [{"logic": "x"}]},
                {"call_id": "stranger", "score": 2, "logics": [{"logic": "y"}]},
            ]},
            response=ResponseShape(logics_key="logics"),
        )
        self.assertEqual(list(scorer.score(["a"]).logics), ["a"])


class TestReasonShapes(unittest.TestCase):
    """Four shapes, because four are what services actually send."""

    def test_a_bare_sentence(self):
        self.assertEqual(_reasons("spoke to a flagged number"),
                         [{"label": "spoke to a flagged number"}])

    def test_a_list_of_sentences(self):
        self.assertEqual(_reasons(["a", "b"]), [{"label": "a"}, {"label": "b"}])

    def test_an_object_of_label_to_value(self):
        self.assertEqual(_reasons({"hour": "03:12"}),
                         [{"label": "hour", "value": "03:12"}])

    def test_rows_pass_through(self):
        rows = _reasons([{"label": "odd hour", "weight": 0.4, "detail": "03:12"}])
        self.assertEqual(rows[0]["weight"], 0.4)
        self.assertEqual(rows[0]["detail"], "03:12")

    def test_nothing_is_nothing(self):
        for empty in (None, "", [], {}):
            self.assertEqual(_reasons(empty), [])

    def test_a_nested_value_is_readable_rather_than_dropped(self):
        rows = _reasons([{"label": "peers", "value": {"a": 1}}])
        self.assertIn("a", rows[0]["value"])


class TestReasonsOnTheWire(unittest.TestCase):
    def test_reasons_are_read_when_the_config_names_them(self):
        config = ScoringConfig(
            enabled=True, url="http://x",
            response=ResponseShape(reasons_key="why"),
        )
        scorer = CallScorer(config)
        scorer._post = lambda payload, package_id="": {"results": [
            {"call_id": "c001", "score": 9.0, "why": ["flagged", "night"]},
        ]}
        fetched = scorer.score(["c001"])
        self.assertEqual(fetched.scores, {"c001": 9.0})
        self.assertEqual(len(fetched.reasons["c001"]), 2)

    def test_no_reasons_key_means_no_reasons(self):
        scorer = CallScorer(ScoringConfig(enabled=True, url="http://x"))
        scorer._post = lambda payload, package_id="": {"results": [
            {"call_id": "c001", "score": 9.0, "why": ["flagged"]},
        ]}
        self.assertEqual(scorer.score(["c001"]).reasons, {})

    def test_a_failed_batch_names_the_calls_it_was_carrying(self):
        """Which is what lets a view paint them apart from the unanswered."""
        scorer = CallScorer(ScoringConfig(enabled=True, url="http://x",
                                          batch_size=1))
        answers = [{"results": [{"call_id": "a", "score": 1.0}]},
                   RuntimeError("boom")]

        def post(payload, package_id=""):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        scorer._post = post
        fetched = scorer.score(["a", "b"])
        self.assertEqual(fetched.failed, ["b"])
        self.assertEqual(fetched.scores, {"a": 1.0})


class TestPackageId(unittest.TestCase):
    """A build can be scoped to a package, case or batch, and the scoring
    service can want that anywhere in its request."""

    def test_a_service_that_does_not_use_it_never_sees_it(self):
        config = ScoringConfig(enabled=True, url="http://x/score")
        self.assertFalse(config.wants_package_id)
        scorer, transport = _scorer({"results": []})
        scorer.score(["a"], package_id="p-1")
        self.assertEqual(transport.sent[0], {"call_ids": ["a"]})

    def test_it_is_substituted_into_the_url(self):
        scorer, _ = _scorer({"results": [{"call_id": "a", "score": 1}]},
                            url="http://x/api/{{package_id}}/score")
        seen = []
        scorer._post = lambda payload, package_id="": (
            seen.append(scorer._url(package_id)) or
            {"results": [{"call_id": "a", "score": 1}]}
        )
        scorer.score(["a"], package_id="case-42")
        self.assertEqual(seen, ["http://x/api/case-42/score"])

    def test_a_slash_in_the_id_stays_one_path_segment(self):
        """An id is a name, not a path. A service handed half of it would
        answer about something else entirely."""
        scorer = CallScorer(ScoringConfig(
            enabled=True, url="http://x/api/{{package_id}}/score"))
        self.assertEqual(
            scorer._url("a/b"), "http://x/api/a%2Fb/score"
        )

    def test_it_is_substituted_into_a_header_and_a_body(self):
        scorer, transport = _scorer(
            {"results": []},
            headers={"X-Package": "{{package_id}}"},
            request=RequestShape(body_template={
                "package": "pkg-{{package_id}}", "ids": "{{call_ids}}",
            }),
        )
        captured = {}

        def post(payload, package_id=""):
            captured["body"] = payload
            return {"results": []}

        scorer._post = post
        scorer.score(["a"], package_id="42")
        self.assertEqual(captured["body"],
                         {"package": "pkg-42", "ids": ["a"]})

    def test_the_placeholder_makes_it_required(self):
        """Sending the literal placeholder to a real service would come back as
        a 404 about a package called '{{package_id}}'."""
        config = ScoringConfig(enabled=True,
                               url="http://x/api/{{package_id}}/score")
        self.assertTrue(config.wants_package_id)
        fetched = CallScorer(config).score(["a"])
        self.assertEqual(fetched.scores, {})
        self.assertIn("package id", fetched.error)

    def test_it_is_wanted_when_only_a_header_uses_it(self):
        config = ScoringConfig(enabled=True, url="http://x",
                               headers={"X-Package": "{{package_id}}"})
        self.assertTrue(config.wants_package_id)

    def test_it_is_wanted_when_only_the_body_uses_it(self):
        config = ScoringConfig(
            enabled=True, url="http://x",
            request=RequestShape(body_template={"p": "{{package_id}}"}),
        )
        self.assertTrue(config.wants_package_id)


class TestScoringColorsConfig(unittest.TestCase):
    def test_a_colour_must_look_like_one(self):
        with self.assertRaises(ConfigError):
            ScoringConfig(colors={"error": "purple"}).validate()

    def test_an_unknown_colour_name_is_a_typo(self):
        with self.assertRaises(ConfigError):
            ScoringConfig(colors={"errror": "#123456"}).validate()

    def test_short_hex_is_fine(self):
        ScoringConfig(colors={"error": "#abc"}).validate()

    def test_the_file_carries_them_through(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "scoring.json"
            path.write_text(json.dumps({
                "enabled": True, "url": "http://x",
                "colors": {"error": "#123456"},
            }), encoding="utf-8")
            config = ScoringConfigLoader().load(path)
        self.assertEqual(config.colors["error"], "#123456")
        self.assertIn("unscored", config.colors)


class TestBuildResultCarriesScores(unittest.TestCase):
    def setUp(self):
        self.result = _built()

    def test_absent_by_default_so_the_payload_is_unchanged(self):
        self.assertIsNone(self.result.scores)
        self.assertNotIn("scores", self.result.as_dict())

    def test_present_once_attached(self):
        self.result.scores = apply_scores(self.result, {})
        payload = self.result.as_dict()["scores"]
        self.assertEqual(payload["aggregate"], "mean")
        self.assertEqual(payload["scale"], {"min": 0.0, "max": 100.0})
        self.assertEqual(len(payload["trees"]), self.result.tree_count())


class TestScoringConfig(unittest.TestCase):
    def test_a_missing_file_disables_the_feature(self):
        config = ScoringConfigLoader().load(example("definitely-not-here.json"))
        self.assertFalse(config.enabled)

    def test_the_shipped_example_is_valid(self):
        config = ScoringConfigLoader().load(example("scoring.example.json"))
        self.assertTrue(config.enabled)
        self.assertEqual(config.aggregate, "mean")
        self.assertEqual(config.response.list_key, "results")

    def test_the_shipped_example_needs_no_environment(self):
        """An example that needs a secret set before it will parse is not an
        example. Pinned so nobody puts a ${VAR} back into it."""
        ScoringConfigLoader().load(example("scoring.example.json"))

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
        self.packages: list[str] = []

    def __call__(self, payload, package_id=""):
        self.sent.append(payload)
        self.packages.append(package_id)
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

        def transport(payload, package_id=""):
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
        # Score the first call high and everything else low, so the tree
        # holding it comes out on top -- lifted by it under the default
        # average, rather than taking its number outright.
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
        self.assertGreater(ranked[0].score, 10.0)
        self.assertLessEqual(ranked[0].score, 90.0)
        self.assertIn(planned[0], [call_id for call_id, _ in ranked[0].contributors])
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


class TestScoringReportsWhatItDid(unittest.TestCase):
    """The phase a build publishes for its scoring pass.

    A build says "running" for the whole of itself, and the forest lands well
    before the scores do. So the pass has to report its own outcome, and the
    distinction that matters is between an unanswered question and a question
    nobody asked: a scoring service that was down must never read as a forest
    nothing wanted to score.
    """

    def _service(self, scorer):
        from calltrees.builds import BuildResolver, BuildService, ResultRenderer
        from calltrees.jobs import JobExecutor, JobStore
        from calltrees.registry import ProviderCatalog

        store = JobStore()
        return BuildService(
            resolver=BuildResolver.default(ProviderCatalog({}), store),
            store=store,
            executor=JobExecutor(max_workers=1),
            renderer=ResultRenderer(),
            scorer=scorer,
        )

    def _score(self, scorer):
        from calltrees.jobs import PhaseState

        result = _built()
        state, note = self._service(scorer)._score(result, lambda line: None)
        return PhaseState(state), note

    def test_a_pass_that_scored_says_how_much_of_the_forest(self):
        from calltrees.jobs import PhaseState

        result = _built()
        ids = plan_scoring(result)
        scorer, _ = _scorer({"results": [{"call_id": i, "score": 40} for i in ids]})

        state, note = self._score(scorer)
        self.assertIs(state, PhaseState.DONE)
        self.assertIn("tree(s)", note)

    def test_a_service_that_could_not_be_reached_is_a_failure(self):
        from calltrees.jobs import PhaseState

        scorer, _ = _scorer({})
        scorer._post = StubTransport({}, fail=RuntimeError("cannot reach http://x"))  # noqa: SLF001

        state, note = self._score(scorer)
        self.assertIs(state, PhaseState.FAILED)
        self.assertIn("cannot reach", note)

    def test_a_server_with_no_scoring_at_all_skips(self):
        from calltrees.jobs import PhaseState

        state, note = self._score(CallScorer(ScoringConfig(enabled=False)))
        self.assertIs(state, PhaseState.SKIPPED)
        self.assertIn("not configured", note)
