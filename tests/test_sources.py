"""Sources: local indexing, adaptive pacing, and the batched remote client.

The remote tests use a fake service and a fake clock, so they exercise the
batching, caching, and 429 handling without a network or a real delay.
"""

from __future__ import annotations

import socket
import unittest
import urllib.error

from calltrees import Lookup, RateLimited, SourceError
from calltrees.engine.domain import Call
from calltrees.engine.errors import unreachable
from calltrees.engine.sources import AdaptiveLimiter, LocalCallSource, RemoteCallSource


def call(call_id: str, caller: str, receiver: str, start: float, end: float) -> Call:
    return Call(start=start, end=end, call_id=call_id, caller=caller, receiver=receiver)


class FakeClock:
    """Monotonic time we control, so pacing tests run instantly."""

    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class TestLocalSource(unittest.TestCase):
    def setUp(self):
        self.calls = [
            call("a", "1", "2", 0, 100),
            call("b", "3", "2", 500, 600),
            call("c", "2", "4", 1000, 1100),
        ]
        self.source = LocalCallSource(self.calls)

    def test_indexes_both_sides(self):
        received = self.source.fetch(["2"], Lookup.TO, -1e9, 1e9)
        placed = self.source.fetch(["2"], Lookup.FROM, -1e9, 1e9)
        self.assertEqual({c.call_id for c in received["2"]}, {"a", "b"})
        self.assertEqual({c.call_id for c in placed["2"]}, {"c"})

    def test_missing_number_returns_empty_list(self):
        found = self.source.fetch(["999"], Lookup.TO, -1e9, 1e9)
        self.assertEqual(found, {"999": []})

    def test_every_requested_number_is_keyed(self):
        found = self.source.fetch(["2", "999"], Lookup.TO, -1e9, 1e9)
        self.assertEqual(set(found), {"2", "999"})

    def test_time_bounds_applied(self):
        found = self.source.fetch(["2"], Lookup.TO, 400, 700)
        self.assertEqual([c.call_id for c in found["2"]], ["b"])

    def test_call_overlapping_lower_bound_included(self):
        # 'a' runs 0..100; a window starting at 50 still overlaps it
        found = self.source.fetch(["2"], Lookup.TO, 50, 200)
        self.assertEqual([c.call_id for c in found["2"]], ["a"])


class TestAdaptiveLimiter(unittest.TestCase):
    def limiter(self, **kw):
        clock = FakeClock()
        defaults = {"start_rate": 4.0, "burst": 1.0, "sleeper": clock.sleep, "clock": clock}
        defaults.update(kw)
        return AdaptiveLimiter(**defaults), clock

    def test_burst_then_paced(self):
        limiter, clock = self.limiter()
        limiter.acquire()               # consumes the single burst token
        start = clock.now
        limiter.acquire()               # must wait for a refill
        self.assertGreater(clock.now, start)
        self.assertEqual(limiter.stats.requests, 2)

    def test_throttle_halves_the_rate(self):
        limiter, _ = self.limiter(start_rate=8.0)
        limiter.on_throttle(retry_after=1.0)
        self.assertEqual(limiter.rate, 4.0)
        limiter.on_throttle(retry_after=1.0)
        self.assertEqual(limiter.rate, 2.0)

    def test_rate_never_falls_below_floor(self):
        limiter, _ = self.limiter(start_rate=1.0, min_rate=0.5)
        for _ in range(10):
            limiter.on_throttle(retry_after=0.1)
        self.assertEqual(limiter.rate, 0.5)

    def test_successes_raise_the_rate(self):
        limiter, _ = self.limiter(start_rate=1.0, increase=0.5, successes_per_step=3)
        for _ in range(3):
            limiter.on_success()
        self.assertEqual(limiter.rate, 1.5)

    def test_rate_never_exceeds_ceiling(self):
        limiter, _ = self.limiter(start_rate=1.0, max_rate=2.0,
                                  increase=1.0, successes_per_step=1)
        for _ in range(10):
            limiter.on_success()
        self.assertEqual(limiter.rate, 2.0)

    def test_retry_after_is_honoured(self):
        limiter, _ = self.limiter()
        delay = limiter.on_throttle(retry_after=10.0)
        self.assertGreaterEqual(delay, 10.0)     # jitter only ever adds
        self.assertLessEqual(delay, 12.5)

    def test_throttle_pauses_the_bucket(self):
        limiter, clock = self.limiter()
        limiter.on_throttle(retry_after=5.0)
        limiter.acquire()
        self.assertGreaterEqual(clock.now, 5.0)


class FakeService:
    """Records every request so batching and caching can be asserted."""

    def __init__(self, records_by_number: dict[str, list[dict]] | None = None,
                 throttle_first: int = 0):
        self.records = records_by_number or {}
        self.throttle_first = throttle_first
        self.requests: list[list[str]] = []

    def __call__(self, numbers, lookup, since, until):
        self.requests.append(list(numbers))
        if self.throttle_first > 0:
            self.throttle_first -= 1
            raise RateLimited(retry_after=0.01)
        out = []
        for number in numbers:
            out.extend(self.records.get(number, []))
        return out


def record(call_id: str, caller: str, receiver: str, start=0, end=60) -> dict:
    return {"call_id": call_id, "caller": caller, "receiver": receiver,
            "start_time": start, "end_time": end}


class TestRemoteSource(unittest.TestCase):
    def make(self, service, **kw):
        clock = FakeClock()
        limiter = AdaptiveLimiter(start_rate=1e6, burst=1e6,
                                  sleeper=clock.sleep, clock=clock)
        defaults = {"limiter": limiter, "chunk_size": 2, "max_workers": 1}
        defaults.update(kw)
        return RemoteCallSource(service, **defaults)

    def test_numbers_are_batched(self):
        service = FakeService()
        source = self.make(service)
        source.fetch(["1", "2", "3", "4", "5"], Lookup.TO, 0, 1e9)
        self.assertEqual([len(r) for r in service.requests], [2, 2, 1])

    def test_results_grouped_by_party(self):
        service = FakeService({"2": [record("a", "1", "2")]})
        source = self.make(service)
        found = source.fetch(["2"], Lookup.TO, 0, 1e9)
        self.assertEqual([c.call_id for c in found["2"]], ["a"])

    def test_unrequested_numbers_discarded(self):
        # the service volunteers a call for a number we did not ask about
        service = FakeService({"2": [record("a", "1", "2"), record("b", "1", "9")]})
        source = self.make(service)
        found = source.fetch(["2"], Lookup.TO, 0, 1e9)
        self.assertEqual(set(found), {"2"})
        self.assertEqual([c.call_id for c in found["2"]], ["a"])

    def test_wrong_side_rows_are_counted_not_just_dropped(self):
        # The provider answered about the number we asked for, but gave us the
        # calls it PLACED when an up-tree needs the ones it RECEIVED. Every row
        # is unusable; the count is what says so.
        service = FakeService({"2": [record("a", "2", "9"), record("b", "2", "8")]})
        source = self.make(service)
        found = source.fetch(["2"], Lookup.TO, 0, 1e9)
        self.assertEqual(found["2"], [])
        self.assertEqual(source.stats.records_wrong_side, 2)

    def test_wrong_side_with_nothing_usable_is_reported(self):
        service = FakeService({"2": [record("a", "2", "9")]})
        said: list[str] = []
        source = self.make(service, progress=said.append)
        source.fetch(["2"], Lookup.TO, 0, 1e9)
        # The message has to name the knob that fixes it, or it is just noise.
        self.assertTrue(any("role_values" in line for line in said), said)

    def test_wrong_side_is_silent_when_the_lookup_still_worked(self):
        # A provider that ignores `role` and returns both sides is fine: the
        # extra rows are surplus, not a fault, and warning about them would
        # train the reader to ignore the warning that matters.
        service = FakeService({"2": [record("a", "1", "2"), record("b", "2", "9")]})
        said: list[str] = []
        source = self.make(service, progress=said.append)
        found = source.fetch(["2"], Lookup.TO, 0, 1e9)
        self.assertEqual([c.call_id for c in found["2"]], ["a"])
        self.assertEqual(source.stats.records_wrong_side, 1)
        self.assertFalse(any("role_values" in line for line in said), said)

    def test_unrelated_numbers_are_not_counted_as_wrong_side(self):
        # Neither party was asked about, so this says nothing about the role
        # vocabulary -- it is just a service volunteering rows.
        service = FakeService({"2": [record("a", "1", "2"), record("b", "7", "9")]})
        source = self.make(service)
        source.fetch(["2"], Lookup.TO, 0, 1e9)
        self.assertEqual(source.stats.records_wrong_side, 0)

    def test_second_lookup_is_cached(self):
        service = FakeService({"2": [record("a", "1", "2")]})
        source = self.make(service)
        source.fetch(["2"], Lookup.TO, 0, 1e9)
        source.fetch(["2"], Lookup.TO, 0, 1e9)
        self.assertEqual(len(service.requests), 1)
        self.assertEqual(source.stats.cache_hits, 1)

    def test_empty_results_are_cached_too(self):
        """A number with no calls must not be asked about twice."""
        service = FakeService()
        source = self.make(service)
        source.fetch(["7"], Lookup.TO, 0, 1e9)
        source.fetch(["7"], Lookup.TO, 0, 1e9)
        self.assertEqual(len(service.requests), 1)

    def test_directions_cached_separately(self):
        service = FakeService()
        source = self.make(service)
        source.fetch(["2"], Lookup.TO, 0, 1e9)
        source.fetch(["2"], Lookup.FROM, 0, 1e9)
        self.assertEqual(len(service.requests), 2)

    def test_duplicate_numbers_fetched_once(self):
        service = FakeService()
        source = self.make(service, chunk_size=50)
        source.fetch(["2", "2", "2"], Lookup.TO, 0, 1e9)
        self.assertEqual(service.requests, [["2"]])

    def test_throttle_is_retried(self):
        service = FakeService({"2": [record("a", "1", "2")]}, throttle_first=2)
        source = self.make(service)
        found = source.fetch(["2"], Lookup.TO, 0, 1e9)
        self.assertEqual([c.call_id for c in found["2"]], ["a"])
        self.assertEqual(len(service.requests), 3)
        self.assertEqual(source.limiter.stats.throttles, 2)

    def test_persistent_throttle_gives_up(self):
        service = FakeService(throttle_first=99)
        source = self.make(service, max_retries=2)
        with self.assertRaises(SourceError):
            source.fetch(["2"], Lookup.TO, 0, 1e9)

    def test_short_calls_filtered(self):
        service = FakeService({"2": [record("a", "1", "2", 0, 5)]})
        source = self.make(service, minimal_call_length=30)
        found = source.fetch(["2"], Lookup.TO, 0, 1e9)
        self.assertEqual(found["2"], [])

    def test_bad_records_counted_not_raised(self):
        service = FakeService({"2": [{"call_id": "broken"}]})
        source = self.make(service)
        found = source.fetch(["2"], Lookup.TO, 0, 1e9)
        self.assertEqual(found["2"], [])
        self.assertEqual(source.stats.records_rejected, 1)


class TestHttpJsonFetcher(unittest.TestCase):
    """The configurable request body and response extraction.

    These build the fetcher and drive it against a stubbed urlopen, so they
    prove the exact bytes that would go on the wire without a network.
    """

    def run_fetcher(self, response, **fetcher_kwargs):
        """Call the fetcher once; return (posted_body, extracted_records)."""
        import json
        import urllib.request
        from unittest import mock

        from calltrees.engine.sources.remote import http_json_fetcher

        captured = {}

        class FakeResponse:
            def read(self):
                return json.dumps(response).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def fake_urlopen(request, timeout=None):
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return FakeResponse()

        fetcher = http_json_fetcher("https://svc.internal/api", **fetcher_kwargs)
        with mock.patch.object(urllib.request, "urlopen", fake_urlopen):
            records = fetcher(["+1", "+2"], Lookup.TO, 1000.0, 2000.0)
        return captured["body"], records

    def test_flat_body_is_the_default(self):
        body, _ = self.run_fetcher([])
        self.assertEqual(
            body,
            {"numbers": ["+1", "+2"], "role": "receiver",
             "start_after": 1000.0, "start_before": 2000.0},
        )

    def test_template_nests_values_where_placed(self):
        template = {
            "field": "{{numbers}}",
            "time_field": {"match": {"start_time": "{{since}}", "end_time": "{{until}}"}},
            "direction": "{{role}}",
        }
        body, _ = self.run_fetcher([], body_template=template)
        self.assertEqual(body["field"], ["+1", "+2"])   # a real array, not text
        self.assertEqual(body["time_field"]["match"],
                         {"start_time": 1000.0, "end_time": 2000.0})
        self.assertEqual(body["direction"], "receiver")

    def test_role_follows_direction(self):
        template = {"direction": "{{role}}"}
        body, _ = self.run_fetcher(
            [], body_template=template, role_values=("terminating", "originating")
        )
        self.assertEqual(body["direction"], "terminating")  # TO -> first value

    def test_time_format_iso(self):
        body, _ = self.run_fetcher([], time_format="iso")
        self.assertEqual(body["start_after"], "1970-01-01T00:16:40+00:00")

    def test_time_format_epoch_ms(self):
        body, _ = self.run_fetcher([], time_format="epoch_ms")
        self.assertEqual(body["start_after"], 1000000)

    def test_embedded_placeholder_is_stringified(self):
        template = {"q": "role={{role}}"}
        body, _ = self.run_fetcher([], body_template=template)
        self.assertEqual(body["q"], "role=receiver")

    def test_exclude_and_min_call_length_placeholders(self):
        template = {
            "a_phone": "{{numbers}}",
            "a_role": "{{role}}",
            "b_phone_number_not": "{{exclude}}",
            "min_len_call": "{{min_call_length}}",
        }
        body, _ = self.run_fetcher(
            [], body_template=template,
            exclude=["+15550199999", "+15550188888"], min_call_length=30,
        )
        self.assertEqual(body["b_phone_number_not"], ["+15550199999", "+15550188888"])
        self.assertEqual(body["min_len_call"], 30)  # a number, not text

    def test_exclude_defaults_to_empty_array(self):
        body, _ = self.run_fetcher([], body_template={"not": "{{exclude}}"})
        self.assertEqual(body["not"], [])

    def test_max_call_length_placeholder(self):
        body, _ = self.run_fetcher(
            [], body_template={"max_len_call": "{{max_call_length}}"},
            max_call_length=600,
        )
        self.assertEqual(body["max_len_call"], 600)   # a number, not text

    def test_max_call_length_defaults_to_no_ceiling(self):
        body, _ = self.run_fetcher([], body_template={"max": "{{max_call_length}}"})
        self.assertEqual(body["max"], 0)

    def test_circle_placeholder_is_substituted(self):
        """It was documented, passed, and missing from the pattern that matches.

        A template using it sent the provider those nine literal characters --
        a filter that reads as a filter and is not one.
        """
        body, _ = self.run_fetcher(
            [], body_template={"only": "{{circle}}"}, circle=["+1", "+9"],
        )
        self.assertEqual(body["only"], ["+1", "+9"])

    def test_every_documented_placeholder_substitutes(self):
        """No value may be passed to the template without the pattern knowing it.

        The circle bug was one name missing from one regex, and nothing failed
        -- the provider simply received a string. This is the guard against the
        next one.
        """
        names = ["numbers", "since", "until", "role", "exclude", "circle",
                 "min_call_length", "max_call_length"]
        template = {name: "{{" + name + "}}" for name in names}
        body, _ = self.run_fetcher([], body_template=template)
        left = [name for name, sent in body.items()
                if isinstance(sent, str) and "{{" in sent]
        self.assertEqual(left, [])

    def test_records_path_walks_nested_response(self):
        response = {"hits": {"rows": [record("a", "1", "2")]}}
        _, records = self.run_fetcher(response, records_path="hits.rows")
        self.assertEqual([r["call_id"] for r in records], ["a"])

    def test_missing_records_path_is_a_clear_error(self):
        with self.assertRaises(SourceError):
            self.run_fetcher({"hits": {}}, records_path="hits.rows")

    def test_http_400_carries_the_services_explanation(self):
        """A refused request must say WHY -- the response body is the answer."""
        import io
        import urllib.error
        import urllib.request
        from unittest import mock

        from calltrees.engine.sources.remote import http_json_fetcher

        def fake_urlopen(request, timeout=None):
            raise urllib.error.HTTPError(
                "https://svc.internal/api", 400, "Bad Request", None,
                io.BytesIO(b'{"error": "time_field must be an object"}'),
            )

        fetcher = http_json_fetcher("https://svc.internal/api")
        with (
            mock.patch.object(urllib.request, "urlopen", fake_urlopen),
            self.assertRaises(SourceError) as ctx,
        ):
            fetcher(["+1"], Lookup.TO, 0.0, 1.0)

        message = str(ctx.exception)
        self.assertIn("400", message)
        self.assertIn("time_field must be an object", message)


class TestCirclePrefetch(unittest.TestCase):
    """The circle optimization: round trips stop scaling with tree depth.

    A 3-hop chain against a remote source needs one request per layer when
    walked normally. With a circle, every number the tree can contain is known
    up front, so the builder prefetches them all in one batch and each layer
    is then answered from cache.
    """

    CHAIN = {
        # keyed by receiver: what a Lookup.TO fetch for that number returns
        "1": [{"call_id": "c1", "caller": "2", "receiver": "1",
               "start_time": 100, "end_time": 160}],
        "2": [{"call_id": "c2", "caller": "3", "receiver": "2",
               "start_time": 40, "end_time": 90}],
        "3": [{"call_id": "c3", "caller": "4", "receiver": "3",
               "start_time": 0, "end_time": 30}],
    }

    def build(self, **overrides):
        from calltrees import TreeParams, build_trees

        service = FakeService(dict(self.CHAIN))
        clock = FakeClock()
        limiter = AdaptiveLimiter(start_rate=1e6, burst=1e6,
                                  sleeper=clock.sleep, clock=clock)
        source = RemoteCallSource(service, limiter=limiter,
                                  chunk_size=50, max_workers=1)
        params = {
            "start_time": 0, "end_time": 200,
            "time_difference_between_calls": 60,
            "phone_numbers_expansion": ["1"],
            "is_tree_up": True, "max_layers": 3,
        }
        params.update(overrides)
        result = build_trees(source, TreeParams(**params))
        return result, service, source

    def test_without_circle_one_request_per_layer(self):
        result, service, _ = self.build()
        self.assertEqual(result.size(), 3)
        self.assertEqual(len(service.requests), 4)  # seed + 3 layers

    def test_with_circle_one_batched_request_total(self):
        result, service, source = self.build(
            phone_numbers_circle=["2", "3", "4"])
        self.assertEqual(result.size(), 3)  # same tree...
        self.assertEqual(len(service.requests), 1)  # ...a quarter the trips
        self.assertEqual(sorted(service.requests[0]), ["1", "2", "3", "4"])
        self.assertGreater(source.stats.cache_hits, 0)  # layers hit the cache


if __name__ == "__main__":
    unittest.main()


class TestUnreachableMessage(unittest.TestCase):
    """What a request that never got an answer says for itself.

    urllib reports a name that does not resolve as `URLError(gaierror(...))`,
    whose text names neither the host nor anything to do about it -- and reads
    like an outage when nothing has been asked of the service yet. The message
    has to separate those two, because a DNS name that is right on the network
    the config was written on and wrong inside a cluster is the single most
    common way this fails in a deployment.
    """

    def test_a_name_that_does_not_resolve_names_the_host(self):
        reason = socket.gaierror(-2, "Name or service not known")
        message = unreachable("https://cdr.internal:8443/v1/records", reason)

        self.assertIn("cdr.internal", message)
        self.assertIn("https://cdr.internal:8443/v1/records", message)
        # It says which question to ask, rather than only that it failed.
        self.assertIn("resolve", message)
        self.assertIn("DNS", message)

    def test_any_other_failure_is_reported_as_it_is(self):
        """A refused connection is not a DNS problem and must not read as one."""
        message = unreachable("http://127.0.0.1:9/x", ConnectionRefusedError(111))

        self.assertIn("cannot reach http://127.0.0.1:9/x", message)
        self.assertNotIn("resolve", message)

    def test_a_dead_name_reaches_the_caller_through_the_fetcher(self):
        """The wiring, not just the sentence: what a provider lookup raises."""
        from unittest import mock

        from calltrees.engine.sources.remote import http_json_fetcher

        def fake_urlopen(request, timeout=None):
            raise urllib.error.URLError(
                socket.gaierror(-2, "Name or service not known")
            )

        fetch = http_json_fetcher("https://cdr.internal/v1/records")
        with (
            mock.patch("urllib.request.urlopen", fake_urlopen),
            self.assertRaises(SourceError) as raised,
        ):
            fetch(["+15550100001"], Lookup.TO, 0, 100)

        self.assertIn("cdr.internal", str(raised.exception))
        self.assertIn("resolve", str(raised.exception))
