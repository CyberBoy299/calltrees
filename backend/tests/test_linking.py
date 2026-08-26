"""The linking rule, in isolation.

These are the sharpest tests in the suite: the whole analysis rests on this
predicate, and its boundaries are exactly where a subtle bug would live.
"""

from __future__ import annotations

import unittest

from calltrees import Call, TreeParams
from calltrees.engine.linking import is_root_call, links, pivot, search_bounds


def call(call_id: str, caller: str, receiver: str, start: float, end: float) -> Call:
    return Call(start=start, end=end, call_id=call_id, caller=caller, receiver=receiver)


class TestUpLinks(unittest.TestCase):
    """Parent P: B -> A. A child must reach B, and precede or overlap P."""

    def setUp(self):
        self.parent = call("p", "B", "A", 1000, 1100)

    def link(self, child, window=300):
        return links(self.parent, child, window, is_tree_up=True)

    def test_clean_predecessor(self):
        self.assertTrue(self.link(call("q", "C", "B", 700, 800)))

    def test_gap_exactly_at_window_links(self):
        self.assertTrue(self.link(call("q", "C", "B", 600, 700)))  # gap == 300

    def test_gap_one_second_past_window_does_not(self):
        self.assertFalse(self.link(call("q", "C", "B", 600, 699)))  # gap == 301

    def test_overlap_links(self):
        self.assertTrue(self.link(call("q", "C", "B", 1050, 1200)))

    def test_child_starting_after_parent_ends_does_not(self):
        self.assertFalse(self.link(call("q", "C", "B", 1101, 1200)))

    def test_child_starting_exactly_at_parent_end_links(self):
        self.assertTrue(self.link(call("q", "C", "B", 1100, 1200)))

    def test_wrong_number_does_not_link(self):
        self.assertFalse(self.link(call("q", "C", "D", 700, 800)))

    def test_direction_matters(self):
        # B -> C is B talking outward, not inward; wrong side for an up-tree
        self.assertFalse(self.link(call("q", "B", "C", 700, 800)))

    def test_zero_window_still_allows_overlap(self):
        self.assertTrue(self.link(call("q", "C", "B", 900, 1000), window=0))
        self.assertFalse(self.link(call("q", "C", "B", 900, 999), window=0))


class TestDownLinks(unittest.TestCase):
    """Parent P: A -> B. A child must be placed by B, and follow or overlap P."""

    def setUp(self):
        self.parent = call("p", "A", "B", 1000, 1100)

    def link(self, child, window=300):
        return links(self.parent, child, window, is_tree_up=False)

    def test_clean_successor(self):
        self.assertTrue(self.link(call("q", "B", "C", 1200, 1300)))

    def test_gap_exactly_at_window_links(self):
        self.assertTrue(self.link(call("q", "B", "C", 1400, 1500)))  # gap == 300

    def test_gap_past_window_does_not(self):
        self.assertFalse(self.link(call("q", "B", "C", 1401, 1500)))

    def test_overlap_links(self):
        self.assertTrue(self.link(call("q", "B", "C", 900, 1050)))

    def test_child_ending_before_parent_starts_does_not(self):
        self.assertFalse(self.link(call("q", "B", "C", 800, 999)))


class TestEitherAnchorReduction(unittest.TestCase):
    """Start-anchoring is always stricter, so OR-ing anchors adds nothing.

    If this ever fails, the documented simplification in linking.py is wrong.
    """

    def test_start_anchor_never_admits_more(self):
        parent = call("p", "B", "A", 1000, 1100)
        window = 300
        for start in range(400, 1200, 7):
            for length in (0, 30, 200, 900):
                child = call("q", "C", "B", start, start + length)
                end_anchored = links(parent, child, window, True)
                start_anchored = (
                    child.receiver == parent.caller
                    and child.start <= parent.end
                    and parent.start - child.start <= window
                )
                if start_anchored:
                    self.assertTrue(end_anchored, f"{start}/{length} admitted by start only")


class TestRootWindow(unittest.TestCase):
    """Bounds mirror an anchor(1000) +/- window(300) band: [700, 1300]."""

    def test_overlapping_anchor_is_a_root(self):
        self.assertTrue(is_root_call(call("r", "A", "B", 900, 1100), 700, 1300))

    def test_just_inside_window(self):
        self.assertTrue(is_root_call(call("r", "A", "B", 1290, 1299), 700, 1300))

    def test_just_outside_window(self):
        self.assertFalse(is_root_call(call("r", "A", "B", 1301, 1400), 700, 1300))
        self.assertFalse(is_root_call(call("r", "A", "B", 500, 699), 700, 1300))

    def test_wide_range_admits_unrelated_calls_as_separate_roots(self):
        """The whole point of a range: many unconnected calls can all be roots."""
        early = call("r1", "A", "B", 0, 10)
        late = call("r2", "C", "D", 900, 910)
        self.assertTrue(is_root_call(early, 0, 1000))
        self.assertTrue(is_root_call(late, 0, 1000))


class TestSearchBounds(unittest.TestCase):
    def params(self, **kw):
        base = {"start_time": 0, "end_time": 0, "time_difference_between_calls": 300,
                    "phone_numbers_expansion": ["+1"], "is_tree_up": True,
                    "max_layers": 4, "max_call_duration": 3600}
        base.update(kw)
        return TreeParams(**base)

    def test_up_reaches_backwards_only(self):
        since, until = search_bounds(self.params(), start=-300, end=300)
        self.assertEqual(until, 300)
        self.assertLess(since, -4 * 3600)

    def test_down_reaches_forwards_only(self):
        since, until = search_bounds(self.params(is_tree_up=False), start=-300, end=300)
        self.assertEqual(since, -300)
        self.assertGreater(until, 4 * 3600)

    def test_reach_grows_with_layers(self):
        shallow, _ = search_bounds(self.params(max_layers=1), 0, 0)
        deep, _ = search_bounds(self.params(max_layers=10), 0, 0)
        self.assertLess(deep, shallow)

    def test_bounds_cover_a_real_chain(self):
        """A chain at the maximum allowed spacing must fall inside the bounds."""
        params = self.params(max_layers=3, time_difference_between_calls=300,
                             max_call_duration=600)
        since, _ = search_bounds(params, 0, 0)
        # worst case: each step back is a full window plus a full-length call
        earliest = -3 * (300 + 600) - 600
        self.assertLessEqual(since, earliest)


class TestPivot(unittest.TestCase):
    def test_up_pivots_on_caller(self):
        self.assertEqual(pivot(call("p", "B", "A", 0, 1), True), "B")

    def test_down_pivots_on_receiver(self):
        self.assertEqual(pivot(call("p", "A", "B", 0, 1), False), "B")


if __name__ == "__main__":
    unittest.main()
