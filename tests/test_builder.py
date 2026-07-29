"""Tree construction: shape, filters, direction, limits, and cycle safety."""

from __future__ import annotations

import unittest

from calltrees import ConfigError, build_trees

from .fixtures import (
    ALL_RECORDS,
    at,
    children_of,
    ids,
    number,
    record,
    source_for,
    up_params,
)


class TestCascade(unittest.TestCase):
    def setUp(self):
        self.result = build_trees(source_for(), up_params())

    def test_two_roots(self):
        self.assertEqual(len(self.result.forests), 1)
        self.assertEqual(len(self.result.forests[0].trees), 2)

    def test_only_cascade_calls(self):
        self.assertEqual(ids(self.result),
                         ["c001", "c002", "c003", "c004", "c005", "c006", "c007", "c008"])

    def tree(self, call_id: str):
        """Look trees up by id, not index -- ordering is asserted separately."""
        return next(t for t in self.result.forests[0].trees
                    if t.call.call_id == call_id)

    def test_shape(self):
        c001 = self.tree("c001")
        self.assertEqual(children_of(c001), ["c003", "c004"])
        self.assertEqual(children_of(c001.children[0]), ["c006"])
        self.assertEqual(children_of(c001.children[0].children[0]), ["c008"])
        self.assertEqual(children_of(c001.children[1]), ["c007"])
        self.assertEqual(children_of(self.tree("c002")), ["c005"])

    def test_roots_sorted_chronologically(self):
        """Pins root ordering: chronological, deterministically."""
        trees = self.result.forests[0].trees
        self.assertEqual([t.call.call_id for t in trees], ["c002", "c001"])
        starts = [t.call.start for t in trees]
        self.assertEqual(starts, sorted(starts))

    def test_depth_and_layers(self):
        self.assertEqual(self.result.depth(), 4)
        self.assertEqual(max(n.layer for n in self.result.walk()), 3)

    def test_children_sorted_by_time(self):
        for node in self.result.walk():
            starts = [c.call.start for c in node.children]
            self.assertEqual(starts, sorted(starts))


class TestDecoys(unittest.TestCase):
    """Each decoy must be rejected for its own distinct reason."""

    def setUp(self):
        self.found = ids(build_trees(source_for(), up_params()))

    def test_too_short_excluded(self):
        self.assertNotIn("d001", self.found)

    def test_only_length_excludes_d001(self):
        loose = build_trees(source_for(minimal_call_length=0),
                            up_params(minimal_call_length=0))
        self.assertIn("d001", ids(loose))

    def test_gap_beyond_window_excluded(self):
        self.assertNotIn("d002", self.found)
        loose = build_trees(source_for(minimal_call_length=0),
                            up_params(minimal_call_length=0))
        self.assertNotIn("d002", ids(loose))

    def test_off_anchor_excluded(self):
        self.assertNotIn("d003", self.found)

    def test_wrong_direction_excluded(self):
        self.assertNotIn("d004", self.found)


class TestExclude(unittest.TestCase):
    """A deny-listed number is never a root and is never expanded into."""

    def test_excluding_a_mid_tree_number_prunes_its_subtree(self):
        # number(4) is the caller of c003; up-tree, its pivot is the caller, so
        # c003 goes -- and with it everything hanging off it (c006, c008).
        result = build_trees(source_for(), up_params(phone_numbers_exclude=[number(4)]))
        found = ids(result)
        for gone in ("c003", "c006", "c008"):
            self.assertNotIn(gone, found)
        self.assertIn("c001", found)   # the rest of the tree survives
        self.assertIn("c004", found)

    def test_excluding_a_seeds_caller_drops_that_root(self):
        # c002's caller is number(3); excluding it removes that whole tree,
        # including its child c005.
        result = build_trees(source_for(), up_params(phone_numbers_exclude=[number(3)]))
        found = ids(result)
        self.assertNotIn("c002", found)
        self.assertNotIn("c005", found)
        self.assertIn("c001", found)

    def test_empty_exclude_changes_nothing(self):
        base = ids(build_trees(source_for(), up_params()))
        with_empty = ids(build_trees(source_for(), up_params(phone_numbers_exclude=[])))
        self.assertEqual(base, with_empty)


class TestTimeRangeManyTrees(unittest.TestCase):
    """A wide range surfaces every unrelated root within it -- many trees, not one.

    d003 is deliberately far outside the default 5-minute band (it is the
    "off-anchor" decoy in TestDecoys) but is still a genuine call into the
    seed. Widening the range must turn it into a real third tree, not merge
    it into an existing one or drop it -- the search range and the linking
    window are independent knobs.
    """

    def test_widening_the_range_adds_a_tree(self):
        narrow = build_trees(source_for(), up_params())
        self.assertEqual(len(narrow.forests[0].trees), 2)

        wide = build_trees(source_for(), up_params(start_time=at(-185), end_time=at(5)))
        self.assertEqual(len(wide.forests[0].trees), 3)
        self.assertIn("d003", ids(wide))


class TestLayerCap(unittest.TestCase):
    def test_one_layer(self):
        result = build_trees(source_for(), up_params(max_layers=1))
        self.assertEqual(len(ids(result)), 5)
        self.assertEqual(max(n.layer for n in result.walk()), 1)

    def test_zero_layers_is_roots_only(self):
        result = build_trees(source_for(), up_params(max_layers=0))
        self.assertEqual(len(ids(result)), 2)

    def test_layers_expanded_reported(self):
        result = build_trees(source_for(), up_params(max_layers=4))
        self.assertEqual(result.layers_expanded, 3)  # nothing left to expand after 3


class TestDirection(unittest.TestCase):
    def setUp(self):
        self.result = build_trees(source_for(), up_params(
            start_time=at(-35),
            end_time=at(-25),
            phone_numbers_expansion=[number(9)],
            is_tree_up=False,
        ))

    def test_diverging_chain(self):
        # d004 belongs here: it is a decoy for UP trees only. Read forwards,
        # the sink calling onwards is a genuine fifth layer.
        self.assertEqual(ids(self.result), ["c001", "c003", "c006", "c008", "d004"])

    def test_starts_at_origin(self):
        self.assertEqual(self.result.forests[0].trees[0].call.call_id, "c008")

    def test_layer_cap_still_governs(self):
        capped = build_trees(source_for(), up_params(
            start_time=at(-35),
            end_time=at(-25),
            phone_numbers_expansion=[number(9)],
            is_tree_up=False,
            max_layers=3,
        ))
        self.assertNotIn("d004", ids(capped))


class TestOverlap(unittest.TestCase):
    def test_overlapping_calls_link(self):
        records = [
            record("p", 20, 10, 0, 2),
            record("q", 30, 20, -1, 1),   # still running when p starts
        ]
        result = build_trees(
            source_for(records), up_params(phone_numbers_expansion=[number(10)])
        )
        self.assertEqual(children_of(result.forests[0].trees[0]), ["q"])


class TestCycleSafety(unittest.TestCase):
    def test_cycle_stops_the_branch(self):
        records = [
            record("x1", 41, 40, -5, -4),    # B -> A
            record("x2", 40, 41, -10, -9),   # A -> B, earlier
        ]
        result = build_trees(source_for(records), up_params(
            phone_numbers_expansion=[number(40)], max_layers=6,
        ))
        self.assertEqual(len(ids(result)), 2)
        self.assertEqual(max(n.layer for n in result.walk()), 1)


class TestFanOutLimit(unittest.TestCase):
    """A hub number must not be allowed to explode the forest."""

    def setUp(self):
        # one hub receiving twelve calls, all of which link
        self.records = [record("root", 60, 10, 0, 2)]
        self.records += [
            record(f"h{i:02d}", 100 + i, 60, -6 - i * 0.1, -3)
            for i in range(12)
        ]

    def test_uncapped_takes_everything(self):
        result = build_trees(source_for(self.records),
                             up_params(phone_numbers_expansion=[number(10)]))
        self.assertEqual(len(result.forests[0].trees[0].children), 12)
        self.assertEqual(result.truncated_nodes, 0)

    def test_capped_truncates_and_flags(self):
        result = build_trees(source_for(self.records), up_params(
            phone_numbers_expansion=[number(10)], fan_out_limit=5,
        ))
        root = result.forests[0].trees[0]
        self.assertEqual(len(root.children), 5)
        self.assertTrue(root.truncated)
        self.assertEqual(result.truncated_nodes, 1)

    def test_truncation_keeps_earliest(self):
        result = build_trees(source_for(self.records), up_params(
            phone_numbers_expansion=[number(10)], fan_out_limit=3,
        ))
        kept = children_of(result.forests[0].trees[0])
        self.assertEqual(kept, ["h11", "h10", "h09"])  # earliest starts first


class TestShapeMeasures(unittest.TestCase):
    """layers() and width() on the planted cascade, before any filtering.

    c001 runs c001 -> (c003, c004) -> (c006, c007) -> c008: 4 tiers, so 3
    expansion steps, and 2 calls in its widest tier. c002 -> c005 is a bare
    chain: 1 step, width 1. Every filter test below leans on these two.
    """

    def setUp(self):
        self.trees = {t.call.call_id: t
                      for t in build_trees(source_for(), up_params()).forests[0].trees}

    def test_layers_counts_steps_not_tiers(self):
        self.assertEqual(self.trees["c001"].depth(), 4)
        self.assertEqual(self.trees["c001"].layers(), 3)
        self.assertEqual(self.trees["c002"].layers(), 1)

    def test_width_is_the_widest_tier(self):
        self.assertEqual(self.trees["c001"].width(), 2)
        self.assertEqual(self.trees["c002"].width(), 1)

    def test_a_lone_root_is_one_layerless_call(self):
        result = build_trees(source_for(), up_params(max_layers=0))
        root = result.forests[0].trees[0]
        self.assertEqual(root.layers(), 0)
        self.assertEqual(root.width(), 1)


class TestShapeFilter(unittest.TestCase):
    """minimal_tree_layers / minimal_tree_width drop whole trees, after growth."""

    def surviving(self, **overrides) -> list[str]:
        result = build_trees(source_for(), up_params(**overrides))
        return [t.call.call_id for t in result.forests[0].trees]

    def test_off_by_default(self):
        self.assertEqual(sorted(self.surviving()), ["c001", "c002"])

    def test_minimum_layers_drops_the_shallow_tree(self):
        self.assertEqual(self.surviving(minimal_tree_layers=2), ["c001"])

    def test_minimum_width_drops_the_bare_chain(self):
        self.assertEqual(self.surviving(minimal_tree_width=2), ["c001"])

    def test_thresholds_at_the_boundary_keep_both(self):
        # c002 is exactly 1 layer and exactly width 1 -- ">=" must keep it.
        self.assertEqual(sorted(self.surviving(minimal_tree_layers=1,
                                               minimal_tree_width=1)),
                         ["c001", "c002"])

    def test_both_must_pass(self):
        # c001 clears the layer bar but not a width bar of 3, so nothing is left.
        self.assertEqual(self.surviving(minimal_tree_layers=3, minimal_tree_width=3), [])

    def test_filtering_everything_keeps_the_empty_forest(self):
        # "this seed produced nothing that qualified" must stay distinguishable
        # from "this seed was never asked about".
        result = build_trees(source_for(), up_params(minimal_tree_width=3))
        self.assertEqual(len(result.forests), 1)
        self.assertEqual(result.forests[0].trees, [])
        self.assertEqual(ids(result), [])

    def test_filtered_count_reported(self):
        result = build_trees(source_for(), up_params(minimal_tree_layers=2))
        self.assertEqual(result.trees_filtered, 1)
        self.assertEqual(result.tree_count(), 1)

    def test_nothing_filtered_reports_zero(self):
        self.assertEqual(build_trees(source_for(), up_params()).trees_filtered, 0)

    def test_survivors_keep_their_whole_subtree(self):
        # Trees go whole: filtering must not prune inside a tree that survives.
        result = build_trees(source_for(), up_params(minimal_tree_width=2))
        self.assertEqual(ids(result), ["c001", "c003", "c004", "c006", "c007", "c008"])

    def test_meta_records_the_thresholds(self):
        meta = build_trees(source_for(),
                           up_params(minimal_tree_layers=2, minimal_tree_width=2))
        payload = meta.as_dict()["meta"]
        self.assertEqual(payload["minimal_tree_layers"], 2)
        self.assertEqual(payload["minimal_tree_width"], 2)
        self.assertEqual(payload["trees_filtered"], 1)

    def test_filter_does_not_touch_the_search(self):
        # Expansion still explores everything; only the result is narrowed. If
        # the filter had leaked into the search, layers_expanded would drop.
        unfiltered = build_trees(source_for(), up_params())
        filtered = build_trees(source_for(), up_params(minimal_tree_width=2))
        self.assertEqual(filtered.layers_expanded, unfiltered.layers_expanded)


class TestValidation(unittest.TestCase):
    def test_negative_window_rejected(self):
        with self.assertRaises(ConfigError):
            build_trees(source_for(), up_params(time_difference_between_calls=-1))

    def test_no_seeds_rejected(self):
        with self.assertRaises(ConfigError):
            build_trees(source_for(), up_params(phone_numbers_expansion=[]))

    def test_zero_fan_out_rejected(self):
        with self.assertRaises(ConfigError):
            build_trees(source_for(), up_params(fan_out_limit=0))

    def test_negative_minimum_layers_rejected(self):
        with self.assertRaises(ConfigError):
            build_trees(source_for(), up_params(minimal_tree_layers=-1))

    def test_negative_minimum_width_rejected(self):
        with self.assertRaises(ConfigError):
            build_trees(source_for(), up_params(minimal_tree_width=-1))

    def test_minimum_layers_above_max_layers_rejected(self):
        # Unreachable by construction -- fail loudly rather than return an
        # empty forest that reads as "nothing found".
        with self.assertRaises(ConfigError):
            build_trees(source_for(), up_params(max_layers=2, minimal_tree_layers=3))


class TestCircle(unittest.TestCase):
    """phone_numbers_circle: trees restricted to a closed circle of numbers.

    The cascade, read against the circle used here ({2, 4, 7, 9}): c001 (2->1)
    and its chain c003 (4->2), c006 (7->4), c008 (9->7) stay -- every linked
    party is in the circle -- while c002's branch (caller 3) and c004's (5) go.
    """

    def test_seeds_with_circle_filters_every_layer(self):
        circle = [number(2), number(4), number(7), number(9)]
        result = build_trees(source_for(),
                             up_params(phone_numbers_circle=circle))
        self.assertEqual(ids(result), ["c001", "c003", "c006", "c008"])

    def test_root_outside_circle_is_dropped(self):
        # c002's caller (3) is outside the circle, so it is not even a root.
        circle = [number(2), number(4), number(7), number(9)]
        result = build_trees(source_for(),
                             up_params(phone_numbers_circle=circle))
        roots = [t.call.call_id for t in result.forests[0].trees]
        self.assertNotIn("c002", roots)

    def test_no_seeds_every_circle_number_seeds_a_tree(self):
        circle = [number(2), number(4)]
        result = build_trees(
            source_for(),
            up_params(phone_numbers_expansion=[], phone_numbers_circle=circle),
        )
        # One forest per circle number, in the order given.
        self.assertEqual([f.seed for f in result.forests], circle)
        # Number 2 received c003 (caller 4, in circle) inside the root band;
        # c004's caller (5) is outside. Number 4 received nothing in-band.
        self.assertEqual(ids(result), ["c003"])
        self.assertEqual(len(result.forests[1].trees), 0)

    def test_exclude_wins_over_circle(self):
        circle = [number(2), number(4)]
        result = build_trees(
            source_for(),
            up_params(phone_numbers_circle=circle,
                      phone_numbers_exclude=[number(4)]),
        )
        self.assertEqual(ids(result), ["c001"])

    def test_seed_may_reappear_inside_its_own_tree(self):
        # A ring back into the seed: the seed counts as circle membership, so
        # the returning call is kept (cycle handling then stops the branch).
        ring = [
            record("r1", 2, 1, 0, 2),
            record("r2", 1, 2, -5, -4),
        ]
        result = build_trees(
            source_for(ring, minimal_call_length=0),
            up_params(phone_numbers_circle=[number(2)], minimal_call_length=0),
        )
        self.assertEqual(ids(result), ["r1", "r2"])

    def test_both_empty_is_rejected(self):
        with self.assertRaises(ConfigError):
            build_trees(source_for(), up_params(phone_numbers_expansion=[]))


class TestDeterminism(unittest.TestCase):
    def test_repeated_builds_match(self):
        first = build_trees(source_for(), up_params()).as_dict()
        second = build_trees(source_for(), up_params()).as_dict()
        self.assertEqual(first, second)

    def test_record_order_does_not_matter(self):
        forward = build_trees(source_for(ALL_RECORDS), up_params()).as_dict()
        backward = build_trees(source_for(list(reversed(ALL_RECORDS))),
                               up_params()).as_dict()
        self.assertEqual(forward, backward)


if __name__ == "__main__":
    unittest.main()
