"""Prefix routing: one logical provider, several prefix-partitioned endpoints.

Three levels:
  - RoutingCallSource     the engine primitive: split numbers, merge results
  - CatalogLoader         parsing and validating a routed provider entry
  - the API, end to end    a build whose tree spans two prefixes / two files
"""

from __future__ import annotations

import json
import time
import unittest
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from calltrees import Lookup, SourceError
from calltrees.app import create_app
from calltrees.engine.domain import Call
from calltrees.engine.sources.routing import PrefixRoute, RoutingCallSource
from calltrees.registry import CatalogLoader
from calltrees.settings import Settings


class RecordingSource:
    """A CallSource that remembers which numbers it was asked for."""

    def __init__(self, tag: str):
        self.tag = tag
        self.seen: list[list[str]] = []

    def fetch(self, numbers, lookup, since, until):
        self.seen.append(list(numbers))
        return {n: [_call(n, self.tag)] for n in numbers}


def _call(number: str, tag: str) -> Call:
    return Call(start=0, end=1, call_id=f"{tag}:{number}", caller="x", receiver=number)


class TestRoutingCallSource(unittest.TestCase):
    def setUp(self):
        self.a = RecordingSource("A")
        self.b = RecordingSource("B")
        self.routing = RoutingCallSource(
            [PrefixRoute(("+1",), self.a), PrefixRoute(("+972",), self.b)]
        )

    def test_each_number_goes_to_its_prefix(self):
        self.routing.fetch(["+15550100001", "+972500", "+15550100002"], Lookup.TO, 0, 1)
        self.assertEqual(self.a.seen, [["+15550100001", "+15550100002"]])
        self.assertEqual(self.b.seen, [["+972500"]])

    def test_results_from_all_routes_are_merged(self):
        found = self.routing.fetch(["+15550100001", "+972500"], Lookup.TO, 0, 1)
        self.assertEqual(found["+15550100001"][0].call_id, "A:+15550100001")
        self.assertEqual(found["+972500"][0].call_id, "B:+972500")

    def test_every_requested_number_is_keyed(self):
        found = self.routing.fetch(["+15550100001"], Lookup.TO, 0, 1)
        self.assertIn("+15550100001", found)

    def test_longest_prefix_wins(self):
        special = RecordingSource("special")
        routing = RoutingCallSource(
            [PrefixRoute(("+1",), self.a), PrefixRoute(("+1555",), special)]
        )
        routing.fetch(["+15550100001", "+14440100001"], Lookup.TO, 0, 1)
        self.assertEqual(special.seen, [["+15550100001"]])  # +1555 beat +1
        self.assertEqual(self.a.seen, [["+14440100001"]])

    def test_unmatched_number_fails_loudly(self):
        with self.assertRaises(SourceError) as ctx:
            self.routing.fetch(["+445550100001"], Lookup.TO, 0, 1)
        self.assertIn("no prefix route", str(ctx.exception))

    def test_default_route_catches_the_rest(self):
        fallback = RecordingSource("default")
        routing = RoutingCallSource([PrefixRoute(("+1",), self.a)], default=fallback)
        routing.fetch(["+15550100001", "+445550100001"], Lookup.TO, 0, 1)
        self.assertEqual(fallback.seen, [["+445550100001"]])


class TestCatalogLoaderRouting(unittest.TestCase):
    def load(self, tmp: Path, entry: dict):
        path = tmp / "providers.json"
        path.write_text(json.dumps({"providers": {"billing": entry}}))
        return CatalogLoader().load(path)

    def setUp(self):
        import tempfile
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.tmp = Path(self.dir.name)

    def test_a_routed_entry_parses(self):
        catalog = self.load(self.tmp, {
            "fields": {"call_id": "id"},
            "routes": [
                {"prefixes": ["+1"], "source": {"type": "http", "url": "https://a/x"}},
                {"prefixes": ["+972"], "source": {"type": "http", "url": "https://b/x"}},
            ],
        })
        provider = catalog.get("billing")
        self.assertTrue(provider.is_routed)
        self.assertEqual(len(provider.routes), 2)
        self.assertEqual(provider.routes[0].prefixes, ("+1",))
        self.assertEqual(provider.public()["type"], "routed")

    def test_source_and_routes_are_mutually_exclusive(self):
        from calltrees import ConfigError
        with self.assertRaises(ConfigError):
            self.load(self.tmp, {
                "source": {"type": "http", "url": "https://a/x"},
                "routes": [{"prefixes": ["+1"], "source": {"type": "http", "url": "https://b/x"}}],
            })

    def test_a_route_needs_prefixes_or_default(self):
        from calltrees import ConfigError
        with self.assertRaises(ConfigError):
            self.load(self.tmp, {
                "routes": [{"source": {"type": "http", "url": "https://a/x"}}],
            })

    def test_a_prefix_cannot_belong_to_two_routes(self):
        from calltrees import ConfigError
        with self.assertRaises(ConfigError):
            self.load(self.tmp, {
                "routes": [
                    {"prefixes": ["+1"], "source": {"type": "http", "url": "https://a/x"}},
                    {"prefixes": ["+1"], "source": {"type": "http", "url": "https://b/x"}},
                ],
            })


# --------------------------------------------------------------------------
# end to end: a build whose tree crosses the prefix boundary
# --------------------------------------------------------------------------

# +1...0001 was called by +972...0002, who was called by +1...0003. Each
# "received-by" call lives in the file for the RECEIVER's prefix, so building
# the tree must query both endpoints -- via routing -- to reach depth 2.
_CALL_A = {  # received by a +1 number -> the +1 endpoint
    "call_id": "c1", "caller": "+97250100002", "receiver": "+15550100001",
    "start_time": "2026-07-20T12:00:00Z", "end_time": "2026-07-20T12:02:00Z",
}
_CALL_B = {  # received by a +972 number -> the +972 endpoint
    "call_id": "c2", "caller": "+15550100003", "receiver": "+97250100002",
    "start_time": "2026-07-20T11:58:00Z", "end_time": "2026-07-20T11:59:00Z",
}


@pytest.fixture
def routed_client(tmp_path: Path) -> TestClient:
    file_us = tmp_path / "us.json"
    file_us.write_text(json.dumps([_CALL_A]))
    file_il = tmp_path / "il.json"
    file_il.write_text(json.dumps([_CALL_B]))

    registry = {"providers": {"billing": {
        "description": "one DB, two prefix-partitioned endpoints",
        "routes": [
            {"prefixes": ["+1"], "source": {"type": "file", "path": str(file_us)}},
            {"prefixes": ["+972"], "source": {"type": "file", "path": str(file_il)}},
        ],
    }}}
    path = tmp_path / "providers.json"
    path.write_text(json.dumps(registry))
    with TestClient(create_app(Settings(registry_path=str(path), max_workers=2))) as c:
        yield c


def test_a_routed_build_spans_both_prefixes(routed_client: TestClient):
    created = routed_client.post("/api/builds", json={"provider": "billing", "params": {
        "start_time": "2026-07-20T11:55:00Z", "end_time": "2026-07-20T12:05:00Z",
        "time_difference_between_calls": 300, "phone_numbers_expansion": ["+15550100001"],
        "is_tree_up": True, "max_layers": 3,
    }})
    assert created.status_code == 202, created.text
    job_id = created.json()["id"]

    deadline = time.time() + 10
    view = {}
    while time.time() < deadline:
        view = routed_client.get(f"/api/builds/{job_id}").json()
        if view["status"] in ("done", "error"):
            break
        time.sleep(0.05)

    assert view["status"] == "done", view.get("error")
    # c1 came from the +1 file, c2 from the +972 file -- routing reached both.
    assert view["summary"]["calls"] == 2
    assert view["summary"]["depth"] == 2

    tree = routed_client.get(f"/api/builds/{job_id}/result?format=json").json()
    ids = sorted(
        node["call_id"]
        for forest in tree["forests"]
        for t in forest["trees"]
        for root in t["roots"]
        for node in _walk(root)
    )
    assert ids == ["c1", "c2"]


def _walk(node: dict):
    yield node
    for child in node.get("children", []):
        yield from _walk(child)


if __name__ == "__main__":
    unittest.main()
