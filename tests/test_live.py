"""Watching a build instead of waiting for one.

A forest published layer by layer has to be two things at once, and the tests
here are mostly about the second: a REAL forest, so a view can draw it without
a special case, and an UNFINISHED one, so nothing that reads it can mistake a
half-built tree for a finding.

The third property is the quiet one: publishing must not change the build. A
`on_layer` that regrouped trees badly, or double-counted a merge, would corrupt
the result for everyone who never asked to watch -- so the last class here
compares a watched build against an unwatched one, byte for byte.

    python -m pytest tests/test_live.py -q
"""

from __future__ import annotations

import json
import time
import unittest
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from calltrees import build_trees
from calltrees.app import create_app
from calltrees.engine.sampledata import build_sample
from calltrees.settings import Settings

from .fixtures import ALL_RECORDS, source_for, up_params


class TestLayerCallback(unittest.TestCase):
    """The builder's side: what `on_layer` is handed, and how often."""

    def setUp(self):
        self.seen = []
        self.result = build_trees(
            source_for(), up_params(),
            on_layer=lambda r: self.seen.append(r.as_dict()),
        )

    def test_published_once_for_the_roots_and_once_per_layer(self):
        # Roots, then one per expansion step that actually expanded.
        self.assertGreaterEqual(len(self.seen), 2)
        self.assertLessEqual(len(self.seen), up_params().max_layers + 1)

    def test_the_forest_only_grows(self):
        counts = [_calls(payload) for payload in self.seen]
        self.assertEqual(counts, sorted(counts))
        self.assertLess(counts[0], counts[-1], "nothing was added after the roots")

    def test_every_snapshot_is_a_drawable_forest(self):
        """Trees, not a bag of nodes -- a view must need no special case."""
        for payload in self.seen:
            self.assertIn("forests", payload)
            for forest in payload["forests"]:
                for tree in forest["trees"]:
                    self.assertIn("roots", tree)
                    self.assertGreater(tree["calls"], 0)
                    self.assertEqual(tree["calls"], _tree_calls(tree))

    def test_a_snapshot_says_it_is_one(self):
        for payload in self.seen:
            self.assertTrue(payload.get("partial"),
                            "a growing forest must declare itself partial")

    def test_the_finished_result_does_not(self):
        """The flag is what stops an unfinished forest reading as a finding."""
        self.assertNotIn("partial", self.result.as_dict())
        self.assertFalse(self.result.partial)

    def test_watching_does_not_change_the_build(self):
        quiet = build_trees(source_for(), up_params())
        self.assertEqual(self.result.as_dict(), quiet.as_dict())

    def test_roots_merged_is_not_multiplied_by_watching(self):
        """The counter regrouping touches. Assigned, never accumulated."""
        quiet = build_trees(source_for(), up_params())
        self.assertEqual(self.result.roots_merged, quiet.roots_merged)


def _calls(payload) -> int:
    return sum(
        tree["calls"] for forest in payload["forests"] for tree in forest["trees"]
    )


def _tree_calls(tree) -> int:
    def count(node):
        return 1 + sum(count(child) for child in node["children"])
    return sum(count(root) for root in tree["roots"])


# --------------------------------------------------------------------------
# the service: a job that publishes, and an API that serves what it published
# --------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    path = tmp_path / "records.json"
    path.write_text(json.dumps(build_sample()), encoding="utf-8")
    registry = {"providers": {"sample": {"source": {"type": "file",
                                                    "path": str(path)}}}}
    registry_path = tmp_path / "providers.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")

    settings = Settings(
        registry_path=str(registry_path),
        llm_config_path=str(tmp_path / "none.json"),
        scoring_config_path=str(tmp_path / "none.json"),
        identity_config_path=str(tmp_path / "none.json"),
        transcripts_config_path=str(tmp_path / "none.json"),
        max_workers=2,
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


PARAMS = {
    "start_time": "2026-07-20T11:55:00Z",
    "end_time": "2026-07-20T12:05:00Z",
    "time_difference_between_calls": 300,
    "phone_numbers_expansion": ["+15550100001"],
    "is_tree_up": True,
    "max_layers": 4,
    "minimal_call_length": 30,
}


def _finish(client: TestClient, job_id: str, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        view = client.get(f"/api/builds/{job_id}").json()
        if view["status"] in ("done", "error"):
            return view
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish within {timeout}s")


def test_a_finished_job_reports_the_layers_it_published(client: TestClient):
    created = client.post("/api/builds", json={"provider": "sample",
                                               "params": PARAMS})
    job_id = created.json()["id"]
    view = _finish(client, job_id)
    assert view["status"] == "done", view["error"]
    # A local source finishes before anything can poll it mid-flight, so the
    # counter is what proves the layers were published at all.
    assert view["partial_seq"] >= 2


def test_live_html_and_json_are_served(client: TestClient):
    created = client.post("/api/builds", json={"provider": "sample",
                                               "params": PARAMS})
    job_id = created.json()["id"]
    _finish(client, job_id)

    page = client.get(f"/api/builds/{job_id}/result?format=html&live=true")
    assert page.status_code == 200
    assert "renderViewer" in page.text

    payload = client.get(f"/api/builds/{job_id}/result?format=json&live=true").json()
    assert payload["forests"]


def test_a_finished_job_ignores_live_and_serves_its_result(client: TestClient):
    """`live` may only ever ADD an answer where there was a 409."""
    created = client.post("/api/builds", json={"provider": "sample",
                                               "params": PARAMS})
    job_id = created.json()["id"]
    _finish(client, job_id)

    live = client.get(f"/api/builds/{job_id}/result?format=json&live=true").json()
    settled = client.get(f"/api/builds/{job_id}/result?format=json").json()
    assert live == settled
    assert "partial" not in settled


def test_a_missing_job_is_still_404_with_live(client: TestClient):
    answer = client.get("/api/builds/nope/result?format=json&live=true")
    assert answer.status_code == 404


def test_the_job_view_carries_the_sequence(client: TestClient):
    created = client.post("/api/builds", json={"provider": "sample",
                                               "params": PARAMS})
    job_id = created.json()["id"]
    view = client.get(f"/api/builds/{job_id}").json()
    assert "partial_seq" in view
    assert isinstance(view["partial_seq"], int)


def test_a_growing_forest_cannot_be_asked_for_as_csv():
    """Only html and json. A CSV of half a forest looks like a whole one."""
    from calltrees.builds.renderer import ResultRenderer
    from calltrees.exceptions import ResultNotReadyError

    with pytest.raises(ResultNotReadyError):
        ResultRenderer().render_live({"forests": []}, "csv")


class TestRenderingAJobThatIsStillRunning(unittest.TestCase):
    """The seam itself, without a race.

    A local source finishes faster than any test can poll it mid-flight, so the
    running-job path is driven directly: a job that has published a layer and
    has not finished is exactly the state `live` exists for, and it must serve
    that layer rather than the 409 it would otherwise be.
    """

    def setUp(self):
        from calltrees.builds import BuildResolver, BuildService, ResultRenderer
        from calltrees.jobs import JobExecutor, JobStore
        from calltrees.registry import ProviderCatalog

        self.store = JobStore()
        self.service = BuildService(
            resolver=BuildResolver.default(ProviderCatalog({}), self.store),
            store=self.store,
            executor=JobExecutor(max_workers=1),
            renderer=ResultRenderer(),
        )
        result = build_trees(source_for(), up_params())
        self.payload = result.as_dict()
        self.job = self.store.create()
        self.job.start()

    def test_before_any_layer_it_says_so(self):
        with pytest.raises(Exception) as raised:
            self.service.render(self.job.id, "json", live=True)
        self.assertIn("not produced a layer", str(raised.value))

    def test_once_a_layer_is_published_it_is_served(self):
        self.job.record_partial({**self.payload, "partial": True})
        rendered = self.service.render(self.job.id, "json", live=True)
        self.assertIn('"partial": true', rendered.body)
        self.assertIn("forests", rendered.body)

    def test_and_as_a_page(self):
        self.job.record_partial({**self.payload, "partial": True})
        rendered = self.service.render(self.job.id, "html", live=True)
        self.assertIn("renderViewer", rendered.body)
        self.assertEqual(rendered.media_type, "text/html; charset=utf-8")

    def test_without_live_a_running_job_is_still_not_ready(self):
        """`live` adds an answer; it never changes the one that was there."""
        self.job.record_partial({**self.payload, "partial": True})
        with pytest.raises(Exception) as raised:
            self.service.render(self.job.id, "json")
        self.assertIn("not finished", str(raised.value))

    def test_a_failed_job_stays_failed_however_it_is_asked(self):
        self.job.record_partial({**self.payload, "partial": True})
        self.job.fail("the provider refused")
        with pytest.raises(Exception) as raised:
            self.service.render(self.job.id, "json", live=True)
        self.assertIn("the provider refused", str(raised.value))

    def test_each_publish_bumps_the_sequence(self):
        self.assertEqual(self.job.snapshot()["partial_seq"], 0)
        self.job.record_partial(self.payload)
        self.job.record_partial(self.payload)
        self.assertEqual(self.job.snapshot()["partial_seq"], 2)


def test_records_build_publishes_too(client: TestClient):
    """Not only the preset path: publishing lives in the builder, so every
    source gets it."""
    created = client.post(
        "/api/builds", json={"records": ALL_RECORDS, "params": PARAMS}
    )
    job_id = created.json()["id"]
    view = _finish(client, job_id)
    assert view["status"] == "done", view["error"]
    assert view["partial_seq"] >= 1
