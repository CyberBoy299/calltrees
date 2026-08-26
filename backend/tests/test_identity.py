"""Identity cards: the planning, the fold, the config, and the client.

Split the way the feature is, like the scoring suite. The sharpest tests are
about the two promises the feature makes rather than about the plumbing:

  * **anything the service sends shows up.** A key the config does not name
    still becomes a field on the card, so adding a field to a directory's
    response never means shipping a release here.
  * **a picture is carried, not linked.** The HTML output makes no external
    requests, so a remote URL that survived into the page would be a broken
    image on exactly the machines this runs on.

    python -m pytest tests/test_identity.py -q
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from calltrees import ConfigError, build_trees
from calltrees.engine.identity import (
    IdentityBook,
    IdentityCard,
    apply_identities,
    plan_identities,
)
from calltrees.identity import (
    IdentityConfig,
    IdentityConfigLoader,
    IdentityFetcher,
    ResponseShape,
    load_identity_config_or_disable,
)

from .fixtures import SINK, example, source_for, up_params

PIXEL = (
    "data:image/gif;base64,"
    "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
)


def _built(**overrides):
    return build_trees(source_for(), up_params(**overrides))


class TestPlanIdentities(unittest.TestCase):
    def setUp(self):
        self.result = _built()
        self.planned = plan_identities(self.result)

    def test_both_parties_of_every_call_are_asked_about(self):
        every = set()
        for node in self.result.walk():
            every.add(node.call.caller)
            every.add(node.call.receiver)
        self.assertEqual(set(self.planned), every)

    def test_numbers_are_distinct(self):
        self.assertEqual(len(self.planned), len(set(self.planned)))

    def test_order_is_stable_across_runs(self):
        self.assertEqual(self.planned, plan_identities(_built()))

    def test_the_seed_is_asked_about_once_however_many_calls_reach_it(self):
        self.assertEqual(self.planned.count(SINK), 1)


class TestApplyIdentities(unittest.TestCase):
    def setUp(self):
        self.result = _built()

    def test_cards_for_numbers_in_the_forest_are_kept(self):
        card = IdentityCard(number=SINK, display="Alice")
        book = apply_identities(self.result, {SINK: card})
        self.assertEqual(book.cards[SINK].display, "Alice")
        self.assertEqual(book.unknown_numbers, 0)

    def test_cards_for_numbers_that_are_not_here_are_dropped_and_counted(self):
        """A shared directory answering a wider question than ours."""
        book = apply_identities(self.result, {
            SINK: IdentityCard(number=SINK),
            "+99999999999": IdentityCard(number="+99999999999"),
        })
        self.assertIn(SINK, book.cards)
        self.assertNotIn("+99999999999", book.cards)
        self.assertEqual(book.unknown_numbers, 1)

    def test_numbers_nobody_knew_are_reported_as_missing(self):
        book = apply_identities(
            self.result, {SINK: IdentityCard(number=SINK)},
            asked=len(plan_identities(self.result)),
        )
        self.assertGreater(book.missing_numbers, 0)

    def test_a_card_with_nothing_but_a_number_is_still_a_card(self):
        book = apply_identities(self.result, {SINK: IdentityCard(number=SINK)})
        self.assertIn(SINK, book.cards)
        self.assertEqual(book.cards[SINK].display, "")

    def test_the_payload_omits_identities_entirely_when_there_are_none(self):
        self.assertNotIn("identities", self.result.as_dict())

    def test_the_payload_carries_them_once_attached(self):
        self.result.identities = apply_identities(
            self.result, {SINK: IdentityCard(number=SINK, display="Alice")}
        )
        payload = self.result.as_dict()
        self.assertEqual(payload["identities"]["cards"][SINK]["display"], "Alice")


class StubTransport:
    """Stands in for the network: whatever `answers` says, in order."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.sent = []

    def __call__(self, payload):
        self.sent.append(payload)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def _fetcher(answers, **config):
    fetcher = IdentityFetcher(IdentityConfig(
        enabled=True, url="http://identity.test", **config
    ))
    fetcher._post = StubTransport(answers)
    return fetcher


class TestFetcherShapes(unittest.TestCase):
    def test_a_list_of_rows(self):
        fetched = _fetcher([{"results": [
            {"number": "+1", "display_name": "Alice", "subtitle": "Dispatcher"},
        ]}]).identify(["+1"])
        self.assertEqual(fetched.cards["+1"].display, "Alice")
        self.assertEqual(fetched.cards["+1"].subtitle, "Dispatcher")

    def test_a_bare_map_of_number_to_row(self):
        fetcher = _fetcher([{"+1": {"display_name": "Alice"}}],
                           response=ResponseShape(list_key=""))
        fetched = fetcher.identify(["+1"])
        self.assertEqual(fetched.cards["+1"].display, "Alice")

    def test_a_dotted_path_walks_a_nested_answer(self):
        fetcher = _fetcher(
            [{"data": {"subjects": [{"number": "+1", "display_name": "Alice"}]}}],
            response=ResponseShape(list_key="data.subjects"),
        )
        self.assertEqual(fetcher.identify(["+1"]).cards["+1"].display, "Alice")

    def test_a_row_with_no_number_cannot_be_filed_and_is_skipped(self):
        fetched = _fetcher([{"results": [{"display_name": "Nobody"}]}]).identify(["+1"])
        self.assertEqual(fetched.cards, {})

    def test_numbers_not_asked_about_are_dropped(self):
        fetched = _fetcher([{"results": [
            {"number": "+1", "display_name": "Alice"},
            {"number": "+2", "display_name": "Stray"},
        ]}]).identify(["+1"])
        self.assertEqual(list(fetched.cards), ["+1"])


class TestEveryFieldSurvives(unittest.TestCase):
    """The promise: a key the config does not name still reaches the card."""

    def setUp(self):
        self.card = _fetcher([{"results": [{
            "number": "+1",
            "display_name": "Alice",
            "fields": {"Employer": "Northline", "Since": "2019"},
            "unit": "Depot 4",
            "handset": "Nokia 105",
            "cleared": True,
        }]}]).identify(["+1"]).cards["+1"]

    def test_configured_fields_are_kept_in_order(self):
        labels = [label for label, _ in self.card.fields]
        self.assertEqual(labels[:2], ["Employer", "Since"])

    def test_unnamed_keys_become_fields_too(self):
        found = dict(self.card.fields)
        self.assertEqual(found["unit"], "Depot 4")
        self.assertEqual(found["handset"], "Nokia 105")

    def test_a_boolean_is_readable_rather_than_true(self):
        self.assertEqual(dict(self.card.fields)["cleared"], "yes")

    def test_a_list_of_label_value_rows_is_accepted_too(self):
        card = _fetcher([{"results": [{
            "number": "+1",
            "fields": [{"label": "Employer", "value": "Northline"}],
        }]}]).identify(["+1"]).cards["+1"]
        self.assertEqual(dict(card.fields)["Employer"], "Northline")

    def test_tags_from_a_list_or_a_comma_separated_string(self):
        rows = _fetcher([{"results": [
            {"number": "+1", "tags": ["a", "b"]},
            {"number": "+2", "tags": "c, d"},
        ]}]).identify(["+1", "+2"]).cards
        self.assertEqual(rows["+1"].tags, ("a", "b"))
        self.assertEqual(rows["+2"].tags, ("c", "d"))


class TestPhotos(unittest.TestCase):
    """A picture is carried in the page or it is not shown."""

    def test_a_data_uri_is_kept(self):
        card = _fetcher([{"results": [{"number": "+1", "photo": PIXEL}]}]) \
            .identify(["+1"]).cards["+1"]
        self.assertEqual(card.photo, PIXEL)

    def test_bare_base64_is_wrapped_in_the_configured_mime(self):
        card = _fetcher([{"results": [{"number": "+1", "photo": "QUJD"}]}],
                        photo_mime="image/png").identify(["+1"]).cards["+1"]
        self.assertEqual(card.photo, "data:image/png;base64,QUJD")

    def test_a_remote_url_is_never_left_in_the_card(self):
        """The offline rule: an <img src="https://..."> would be a broken
        image every time on the networks this runs on."""
        card = _fetcher([{"results": [
            {"number": "+1", "photo": "https://example.test/face.jpg"},
        ]}], inline_photos=False).identify(["+1"]).cards["+1"]
        self.assertEqual(card.photo, "")

    def test_an_unreachable_photo_costs_the_photo_and_nothing_else(self):
        fetcher = _fetcher([{"results": [
            {"number": "+1", "display_name": "Alice",
             "photo": "http://127.0.0.1:1/face.jpg"},
        ]}], timeout_seconds=0.25)
        card = fetcher.identify(["+1"]).cards["+1"]
        self.assertEqual(card.photo, "")
        self.assertEqual(card.display, "Alice")


class TestFetcherIsolatesFailure(unittest.TestCase):
    def test_a_transport_failure_is_reported_not_raised(self):
        fetched = _fetcher([RuntimeError("connection refused")]).identify(["+1"])
        self.assertEqual(fetched.cards, {})
        self.assertIn("connection refused", fetched.error)

    def test_one_bad_batch_keeps_the_good_ones(self):
        fetcher = _fetcher(
            [{"results": [{"number": "+1", "display_name": "Alice"}]},
             RuntimeError("boom")],
            batch_size=1,
        )
        fetched = fetcher.identify(["+1", "+2"])
        self.assertIn("+1", fetched.cards)
        self.assertIn("1 batch(es) failed", fetched.error)

    def test_an_unconfigured_fetcher_explains_itself(self):
        fetched = IdentityFetcher(IdentityConfig()).identify(["+1"])
        self.assertIn("not configured", fetched.error)

    def test_nothing_to_look_up_is_not_an_error(self):
        self.assertEqual(IdentityFetcher(IdentityConfig()).identify([]).error, "")

    def test_the_cap_truncates_and_says_so(self):
        fetcher = _fetcher([{"results": []}], max_numbers=1)
        fetched = fetcher.identify(["+1", "+2", "+3"])
        self.assertEqual(fetched.truncated, 2)


class TestIdentityConfig(unittest.TestCase):
    def test_a_missing_file_disables_the_feature(self):
        config = IdentityConfigLoader().load("does/not/exist.json")
        self.assertFalse(config.enabled)

    def test_the_shipped_example_is_valid(self):
        config = IdentityConfigLoader().load(example("identity.example.json"))
        self.assertTrue(config.enabled)
        self.assertTrue(config.url)
        self.assertTrue(config.inline_photos)

    def test_comments_are_stripped_at_every_depth(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "identity.json"
            path.write_text(json.dumps({
                "_comment": ["prose"],
                "enabled": True,
                "url": "http://x",
                "response": {"_comment_x": "more prose", "number_key": "msisdn"},
            }), encoding="utf-8")
            config = IdentityConfigLoader().load(path)
        self.assertEqual(config.response.number_key, "msisdn")

    def test_an_unknown_key_is_an_error(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "identity.json"
            path.write_text(json.dumps({"enabled": True, "url": "http://x",
                                        "batch_sizes": 10}), encoding="utf-8")
            with self.assertRaises(ConfigError):
                IdentityConfigLoader().load(path)

    def test_enabled_without_a_url_is_an_error(self):
        with self.assertRaises(ConfigError):
            IdentityConfig(enabled=True).validate()

    def test_a_broken_file_disables_the_feature_it_does_not_raise(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "identity.json"
            path.write_text("{ not json", encoding="utf-8")
            config = load_identity_config_or_disable(path)
        self.assertFalse(config.enabled)


class TestBookShape(unittest.TestCase):
    def test_an_empty_book_reports_nothing_missing(self):
        self.assertEqual(IdentityBook().missing_numbers, 0)

    def test_as_dict_is_json_safe(self):
        book = IdentityBook(cards={"+1": IdentityCard(
            number="+1", display="Alice", tags=("a",), fields=(("Role", "Driver"),)
        )}, asked=1)
        json.dumps(book.as_dict())   # must not raise
        self.assertEqual(
            book.as_dict()["cards"]["+1"]["fields"],
            [{"label": "Role", "value": "Driver"}],
        )
