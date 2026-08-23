"""Tree construction: shape, filters, direction, limits, and cycle safety."""

from __future__ import annotations

import unittest

from calltrees import ConfigError, build_trees

from .fixtures import (
    ALL_RECORDS,
    at,
    children_of,
    grouping,
    ids,
    node,
    number,
    record,
    source_for,
    trees,
    up_params,
)


class TestCascade(unittest.TestCase):
    """The planted cascade: two root calls, close enough to be one tree.

    c002 (11:59:00-12:00:30) and c001 (12:00:00-12:02:00) overlap, so the sink
    took them as one burst rather than twice over. They share a tree and each
    keeps its own branch.
    """

    def setUp(self):
        self.result = build_trees(source_for(), up_params())

    def test_two_roots_one_tree(self):
        self.assertEqual(len(self.result.forests), 1)
        self.assertEqual(grouping(self.result), [["c002", "c001"]])

    def test_only_cascade_calls(self):
        self.assertEqual(ids(self.result),
                         ["c001", "c002", "c003", "c004", "c005", "c006", "c007", "c008"])

    def test_shape(self):
        c001 = node(self.result, "c001")
        self.assertEqual(children_of(c001), ["c003", "c004"])
        self.assertEqual(children_of(c001.children[0]), ["c006"])
        self.assertEqual(children_of(c001.children[0].children[0]), ["c008"])
        self.assertEqual(children_of(c001.children[1]), ["c007"])
        self.assertEqual(children_of(node(self.result, "c002")), ["c005"])

    def test_roots_sorted_chronologically(self):
        """Pins root ordering inside a tree: chronological, deterministically."""
        roots = trees(self.result)[0].roots
        self.assertEqual([r.call.call_id for r in roots], ["c002", "c001"])
        self.assertEqual([r.call.start for r in roots],
                         sorted(r.call.start for r in roots))

    def test_merge_is_reported(self):
        self.assertEqual(self.result.roots_merged, 1)

    def test_tree_shape_spans_both_roots(self):
        tree = trees(self.result)[0]
        self.assertEqual(tree.size(), 8)
        self.assertEqual(tree.depth(), 4)
        self.assertEqual(tree.layers(), 3)
        self.assertEqual(tree.width(), 3)   # c005 joins c003 and c004 on layer 1

    def test_depth_and_layers(self):
        self.assertEqual(self.result.depth(), 4)
        self.assertEqual(max(n.layer for n in self.result.walk()), 3)

    def test_children_sorted_by_time(self):
        for parent in self.result.walk():
            starts = [c.call.start for c in parent.children]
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
    """A wide range surfaces unrelated roots -- and only genuinely unrelated
    ones become their own tree.

    d003 is deliberately far outside the default 5-minute band (it is the
    "off-anchor" decoy in TestDecoys) but is still a genuine call into the
    seed. Widening the range must turn it into a real second tree, not merge
    it into the cascade or drop it: three hours is far outside the window, so
    it is a separate episode -- the search range and the linking window stay
    independent knobs.
    """

    def test_widening_the_range_adds_a_tree(self):
        narrow = build_trees(source_for(), up_params())
        self.assertEqual(len(narrow.forests[0].trees), 1)

        wide = build_trees(source_for(), up_params(start_time=at(-185), end_time=at(5)))
        self.assertEqual(grouping(wide), [["d003"], ["c002", "c001"]])
        self.assertIn("d003", ids(wide))

    def test_a_far_root_does_not_merge(self):
        wide = build_trees(source_for(), up_params(start_time=at(-185), end_time=at(5)))
        self.assertEqual(wide.roots_merged, 1)   # c001 into c002's tree, and no more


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
        self.assertEqual(grouping(self.result), [["c008"]])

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
        self.assertEqual(children_of(result.forests[0].trees[0].roots[0]), ["q"])


class TestRootsMerge(unittest.TestCase):
    """Roots within the window of each other are one episode, so one tree.

    The seed working through several numbers in a row, or the same pair
    speaking repeatedly, is one thing that happened. Splitting it into a tree
    per call would report the same event several times over.
    """

    def loose(self, records, **overrides):
        return build_trees(source_for(records, minimal_call_length=0),
                           up_params(minimal_call_length=0, **overrides))

    def test_repeated_calls_between_one_pair_share_a_tree(self):
        result = self.loose([
            record("r1", 2, 1, -4, -3),
            record("r2", 2, 1, -2, -1),
            record("r3", 2, 1, 0, 1),
        ])
        self.assertEqual(grouping(result), [["r1", "r2", "r3"]])

    def test_the_seed_ringing_round_is_one_tree(self):
        # down-tree: the seed calls three numbers one after the other, then
        # one more an hour later that has nothing to do with the burst.
        result = self.loose(
            [record("s1", 1, 20, 0, 1), record("s2", 1, 21, 2, 3),
             record("s3", 1, 22, 4, 5), record("far", 1, 23, 60, 61)],
            is_tree_up=False, phone_numbers_expansion=[number(1)],
            start_time=at(-5), end_time=at(65),
        )
        self.assertEqual(grouping(result), [["s1", "s2", "s3"], ["far"]])

    def test_a_gap_wider_than_the_window_starts_a_new_tree(self):
        # 6 minutes between one ending and the next starting, against a
        # 5-minute window: two episodes.
        result = self.loose(
            [record("a", 2, 1, -8, -6), record("b", 3, 1, 0, 1)],
            start_time=at(-10),
        )
        self.assertEqual(grouping(result), [["a"], ["b"]])

    def test_the_window_boundary_still_merges(self):
        # exactly 300s between one ending and the next starting -- "<=" holds.
        result = self.loose(
            [record("a", 2, 1, -8, -5), record("b", 3, 1, 0, 1)],
            start_time=at(-10),
        )
        self.assertEqual(grouping(result), [["a", "b"]])

    def test_a_long_root_holds_the_group_together(self):
        # 'long' runs right through 'late'; chaining on a running end rather
        # than pairwise is what keeps all three in one tree.
        result = self.loose(
            [record("long", 2, 1, -20, 0), record("early", 3, 1, -19, -18),
             record("late", 4, 1, 2, 3)],
            start_time=at(-25),
        )
        self.assertEqual(grouping(result), [["long", "early", "late"]])

    def test_merging_does_not_reach_across_seeds(self):
        # Two seeds are analysed independently, so each keeps its own forest
        # even where the calls would have merged had they shared a seed.
        result = self.loose(
            [record("a", 3, 1, 0, 1), record("b", 3, 2, 1, 2)],
            phone_numbers_expansion=[number(1), number(2)],
        )
        self.assertEqual(grouping(result, 0), [["a"]])
        self.assertEqual(grouping(result, 1), [["b"]])


class TestRepeatMarking(unittest.TestCase):
    """A pair speaking more than once in one tree says so on every call."""

    def test_run_is_numbered_in_order(self):
        result = build_trees(source_for([
            record("r1", 2, 1, -4, -3),
            record("r2", 2, 1, -2, -1),
            record("r3", 2, 1, 0, 1),
        ], minimal_call_length=0), up_params(minimal_call_length=0))
        marks = [(node(result, i).repeat_index, node(result, i).repeat_count)
                 for i in ("r1", "r2", "r3")]
        self.assertEqual(marks, [(1, 3), (2, 3), (3, 3)])

    def test_a_lone_call_is_one_of_one(self):
        result = build_trees(source_for(), up_params())
        self.assertEqual(node(result, "c001").repeat_count, 1)
        self.assertEqual(node(result, "c001").repeat_index, 1)

    def test_counted_per_tree_not_per_forest(self):
        # The same pair in two separate episodes: each run starts again at 1.
        result = build_trees(source_for([
            record("e1", 2, 1, -1, 0),
            record("e2", 2, 1, 60, 61),
        ], minimal_call_length=0),
            up_params(minimal_call_length=0, start_time=at(-5), end_time=at(65)))
        self.assertEqual(grouping(result), [["e1"], ["e2"]])
        self.assertEqual(node(result, "e1").repeat_count, 1)
        self.assertEqual(node(result, "e2").repeat_count, 1)


class TestOneCallOneNode(unittest.TestCase):
    """A call reached from two parents is linked twice, never copied.

    The extra link is kept on the parent that lost the race, and the two
    branches it joins end up in one tree -- which is what stops the same call,
    and everything beneath it, from being reported as two findings.
    """

    def setUp(self):
        # 'e' links to both 'c' and 'd', which hang off two different roots.
        self.result = build_trees(source_for([
            record("a", 2, 1, 0, 2),
            record("b", 3, 1, 0, 2),
            record("c", 4, 2, -5, -4),
            record("d", 4, 3, -5, -4),
            record("e", 9, 4, -10, -9),
        ], minimal_call_length=0), up_params(minimal_call_length=0))

    def test_the_shared_call_appears_once(self):
        self.assertEqual(ids(self.result), ["a", "b", "c", "d", "e"])
        node(self.result, "e")   # asserts exactly one node holds it

    def test_the_second_parent_keeps_the_link(self):
        first, second = node(self.result, "c"), node(self.result, "d")
        self.assertEqual(children_of(first), ["e"])
        self.assertEqual(children_of(second), [])
        self.assertEqual(second.also_links_to, ["e"])
        self.assertEqual(self.result.cross_links, 1)

    def test_both_branches_land_in_one_tree(self):
        self.assertEqual(grouping(self.result), [["a", "b"]])

    def test_shared_branches_fuse_even_when_roots_are_apart(self):
        """Only the shared call joins these two, not the window.

        The roots are 14 minutes apart, far outside the 5-minute window, so
        nothing about their timing puts them together. Long overlapping calls
        let each still reach 'e', and reaching the same call is what makes
        them one tree.
        """
        result = build_trees(source_for([
            record("a", 2, 1, -28, -18),
            record("b", 3, 1, -52, -42),
            record("c", 4, 2, -34, -24),
            record("d", 4, 3, -46, -36),
            record("e", 9, 4, -40, -30),
        ], minimal_call_length=0),
            up_params(minimal_call_length=0, start_time=at(-60), end_time=at(-15)))
        self.assertEqual(grouping(result), [["b", "a"]])
        self.assertEqual(result.cross_links, 1)
        self.assertEqual(result.roots_merged, 1)
        self.assertEqual(children_of(node(result, "d")), ["e"])
        self.assertEqual(node(result, "c").also_links_to, ["e"])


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
        self.assertEqual(len(node(result, "root").children), 12)
        self.assertEqual(result.truncated_nodes, 0)

    def test_capped_truncates_and_flags(self):
        result = build_trees(source_for(self.records), up_params(
            phone_numbers_expansion=[number(10)], fan_out_limit=5,
        ))
        root = node(result, "root")
        self.assertEqual(len(root.children), 5)
        self.assertTrue(root.truncated)
        self.assertEqual(result.truncated_nodes, 1)

    def test_truncation_keeps_earliest(self):
        result = build_trees(source_for(self.records), up_params(
            phone_numbers_expansion=[number(10)], fan_out_limit=3,
        ))
        kept = children_of(node(result, "root"))
        self.assertEqual(kept, ["h11", "h10", "h09"])  # earliest starts first


def wide_params(**overrides):
    """The cascade plus d003, three hours earlier and far outside the window.

    Two trees of deliberately different shape: the cascade
    (c002, c001) -> ... -> c008, 3 expansion steps and 3 calls across its
    widest tier, and d003 alone, a single call that went nowhere. Every shape
    test below leans on that pair.
    """
    defaults = {"start_time": at(-185), "end_time": at(5)}
    defaults.update(overrides)
    return up_params(**defaults)


class TestShapeMeasures(unittest.TestCase):
    """layers() and width() on a whole tree, before any filtering."""

    def setUp(self):
        self.trees = {t.roots[0].call.call_id: t
                      for t in trees(build_trees(source_for(), wide_params()))}

    def test_layers_counts_steps_not_tiers(self):
        self.assertEqual(self.trees["c002"].depth(), 4)
        self.assertEqual(self.trees["c002"].layers(), 3)
        self.assertEqual(self.trees["d003"].layers(), 0)

    def test_width_is_the_widest_tier(self):
        # layer 1 holds c005 (under c002) alongside c003 and c004 (under c001):
        # width is measured across the tree, not per root.
        self.assertEqual(self.trees["c002"].width(), 3)
        self.assertEqual(self.trees["d003"].width(), 1)

    def test_a_lone_root_is_one_layerless_call(self):
        self.assertEqual(self.trees["d003"].size(), 1)
        self.assertEqual(self.trees["d003"].depth(), 1)

    def test_merged_roots_widen_layer_zero(self):
        result = build_trees(source_for(), up_params(max_layers=0))
        tree = trees(result)[0]
        self.assertEqual(tree.layers(), 0)
        self.assertEqual(tree.width(), 2)   # c002 and c001, one episode


class TestShapeFilter(unittest.TestCase):
    """minimal_tree_layers / minimal_tree_width drop whole trees, after growth."""

    def surviving(self, **overrides) -> list[list[str]]:
        return grouping(build_trees(source_for(), wide_params(**overrides)))

    def test_off_by_default(self):
        self.assertEqual(self.surviving(), [["d003"], ["c002", "c001"]])

    def test_minimum_layers_drops_the_shallow_tree(self):
        self.assertEqual(self.surviving(minimal_tree_layers=2), [["c002", "c001"]])

    def test_minimum_width_drops_the_bare_chain(self):
        self.assertEqual(self.surviving(minimal_tree_width=2), [["c002", "c001"]])

    def test_thresholds_at_the_boundary_keep_both(self):
        # d003 is exactly 0 layers and exactly width 1 -- ">=" must keep it.
        self.assertEqual(self.surviving(minimal_tree_layers=0, minimal_tree_width=1),
                         [["d003"], ["c002", "c001"]])

    def test_layer_threshold_is_inclusive(self):
        # the cascade is exactly 3 layers deep, so a bar of 3 must keep it.
        self.assertEqual(self.surviving(minimal_tree_layers=3), [["c002", "c001"]])

    def test_both_must_pass(self):
        # the cascade clears a layer bar of 3 but not a width bar of 4.
        self.assertEqual(self.surviving(minimal_tree_layers=3, minimal_tree_width=4), [])

    def test_filtering_everything_keeps_the_empty_forest(self):
        # "this seed produced nothing that qualified" must stay distinguishable
        # from "this seed was never asked about".
        result = build_trees(source_for(), up_params(minimal_tree_width=4))
        self.assertEqual(len(result.forests), 1)
        self.assertEqual(result.forests[0].trees, [])
        self.assertEqual(ids(result), [])

    def test_filtered_count_reported(self):
        result = build_trees(source_for(), wide_params(minimal_tree_layers=2))
        self.assertEqual(result.trees_filtered, 1)
        self.assertEqual(result.tree_count(), 1)

    def test_nothing_filtered_reports_zero(self):
        self.assertEqual(build_trees(source_for(), wide_params()).trees_filtered, 0)

    def test_survivors_keep_their_whole_subtree(self):
        # Trees go whole: filtering must not prune inside a tree that survives.
        result = build_trees(source_for(), wide_params(minimal_tree_width=2))
        self.assertEqual(ids(result), ["c001", "c002", "c003", "c004",
                                       "c005", "c006", "c007", "c008"])

    def test_meta_records_the_thresholds(self):
        meta = build_trees(source_for(),
                           wide_params(minimal_tree_layers=2, minimal_tree_width=2))
        payload = meta.as_dict()["meta"]
        self.assertEqual(payload["minimal_tree_layers"], 2)
        self.assertEqual(payload["minimal_tree_width"], 2)
        self.assertEqual(payload["trees_filtered"], 1)

    def test_filter_does_not_touch_the_search(self):
        # Expansion still explores everything; only the result is narrowed. If
        # the filter had leaked into the search, layers_expanded would drop.
        unfiltered = build_trees(source_for(), wide_params())
        filtered = build_trees(source_for(), wide_params(minimal_tree_width=2))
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

    def test_negative_maximum_call_length_rejected(self):
        with self.assertRaises(ConfigError):
            build_trees(source_for(), up_params(maximal_call_length=-1))

    def test_a_ceiling_below_the_floor_is_rejected(self):
        # No call can be both, so every record would be filtered out and the
        # forest would come back empty as though the data held nothing.
        with self.assertRaises(ConfigError):
            build_trees(source_for(),
                        up_params(minimal_call_length=120, maximal_call_length=60))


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
        roots = [call_id for tree in grouping(result) for call_id in tree]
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
