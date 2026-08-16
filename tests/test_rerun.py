"""Running again on calls already fetched.

The point of `from_build` is a short loop: most of what happens after a build
is the same question asked slightly differently -- a wider window, a shape
filter, the other direction, scores this time -- and every one of those used to
mean fetching the same rows from the provider again.

So the tests that matter are not about the arithmetic (the builder is the same
builder and is pinned elsewhere). They are:

  * no provider traffic. The whole point. Proved by pointing the re-run at a
    provider file that no longer exists.
  * the same answer as a fresh build, given the same parameters.
  * honest about what it cannot do -- a re-run cannot reach calls that were
    never fetched, and must find less rather than pretending.
  * a bad `from_build` fails the POST, not the job.

    python -m pytest tests/test_rerun.py -q
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from calltrees.app import create_app
from calltrees.engine.sampledata import build_sample
from calltrees.settings import Settings

SEED = "+15550100001"
PARAMS = {
    "start_time": "2026-07-20T11:55:00Z",
    "end_time": "2026-07-20T12:05:00Z",
    "time_difference_between_calls": 300,
    "phone_numbers_expansion": [SEED],
    "is_tree_up": True,
    "max_layers": 4,
    "minimal_call_length": 30,
}


@pytest.fixture
def records_path(tmp_path: Path) -> Path:
    path = tmp_path / "records.json"
    path.write_text(json.dumps(build_sample()), encoding="utf-8")
    return path


@pytest.fixture
def client(tmp_path: Path, records_path: Path) -> TestClient:
    registry = {"providers": {"sample": {"source": {"type": "file",
                                                    "path": str(records_path)}}}}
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


def run(client: TestClient, payload: dict, timeout: float = 15.0) -> dict:
    created = client.post("/api/builds", json=payload)
    assert created.status_code == 202, created.text
    job_id = created.json()["id"]
    deadline = time.time() + timeout
    while time.time() < deadline:
        view = client.get(f"/api/builds/{job_id}").json()
        if view["status"] in ("done", "error"):
            view["id"] = job_id
            return view
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish within {timeout}s")


def test_a_rerun_reproduces_the_build_it_came_from(client: TestClient):
    first = run(client, {"provider": "sample", "params": PARAMS})
    assert first["status"] == "done", first["error"]

    again = run(client, {"from_build": first["id"], "params": PARAMS})
    assert again["status"] == "done", again["error"]
    assert again["summary"]["calls"] == first["summary"]["calls"]
    assert again["summary"]["trees"] == first["summary"]["trees"]

    before = client.get(f"/api/builds/{first['id']}/result?format=json").json()
    after = client.get(f"/api/builds/{again['id']}/result?format=json").json()
    assert before["forests"] == after["forests"]


def test_a_rerun_never_touches_the_provider(client: TestClient, records_path: Path):
    """The claim the whole feature rests on, proved by taking the file away."""
    first = run(client, {"provider": "sample", "params": PARAMS})
    assert first["status"] == "done"

    records_path.unlink()
    # A fresh build must now fail...
    broken = run(client, {"provider": "sample", "params": PARAMS})
    assert broken["status"] == "error"
    # ...and the re-run must not care in the slightest.
    again = run(client, {"from_build": first["id"], "params": PARAMS})
    assert again["status"] == "done", again["error"]
    assert again["summary"]["calls"] == first["summary"]["calls"]


def test_a_rerun_says_so_in_its_progress(client: TestClient):
    first = run(client, {"provider": "sample", "params": PARAMS})
    again = run(client, {"from_build": first["id"], "params": PARAMS})
    assert any("no provider traffic" in line for line in again["progress"]), \
        again["progress"]


def test_changing_a_filter_costs_nothing(client: TestClient):
    """The ordinary use: same calls, a different question of them."""
    first = run(client, {"provider": "sample", "params": PARAMS})
    narrowed = run(client, {
        "from_build": first["id"],
        "params": {**PARAMS, "minimal_tree_layers": 3},
    })
    assert narrowed["status"] == "done", narrowed["error"]
    assert narrowed["summary"]["trees"] <= first["summary"]["trees"]


def test_a_rerun_cannot_reach_calls_that_were_never_fetched(client: TestClient):
    """The honest limit. A wider range finds LESS, not more -- and that has to
    stay true, or a re-run would quietly answer a question it cannot."""
    narrow = run(client, {"provider": "sample", "params": PARAMS})
    wide = {**PARAMS, "start_time": "2026-07-20T08:55:00Z"}

    fresh = run(client, {"provider": "sample", "params": wide})
    reused = run(client, {"from_build": narrow["id"], "params": wide})
    assert reused["status"] == "done", reused["error"]
    assert reused["summary"]["calls"] <= fresh["summary"]["calls"]


def test_an_unknown_build_is_a_400_not_a_failed_job(client: TestClient):
    answer = client.post("/api/builds", json={"from_build": "nope",
                                              "params": PARAMS})
    assert answer.status_code == 400
    assert "no build" in answer.json()["detail"]


def test_an_unfinished_build_cannot_be_rerun(client: TestClient, tmp_path: Path):
    """A re-run against a moving dataset would be reproducible by nobody."""
    from calltrees.builds.strategies import PreviousBuildStrategy
    from calltrees.exceptions import JobNotFoundError  # noqa: F401 -- documented
    from calltrees.jobs import JobStore

    store = JobStore()
    job = store.create()          # queued, never run
    strategy = PreviousBuildStrategy(store)

    from calltrees import ConfigError
    from calltrees.api.schemas import BuildRequest

    request = BuildRequest(from_build=job.id, params=PARAMS)
    with pytest.raises(ConfigError) as raised:
        strategy.resolve(request)
    assert "not finished" in str(raised.value)


def test_exactly_one_source_still_means_exactly_one(client: TestClient):
    answer = client.post("/api/builds", json={
        "provider": "sample", "from_build": "x", "params": PARAMS,
    })
    assert answer.status_code == 422


def test_a_rerun_of_a_rerun_works(client: TestClient):
    """Nothing about the reused source stops it being reused again."""
    first = run(client, {"provider": "sample", "params": PARAMS})
    second = run(client, {"from_build": first["id"], "params": PARAMS})
    third = run(client, {"from_build": second["id"], "params": PARAMS})
    assert third["status"] == "done", third["error"]
    assert third["summary"]["calls"] == first["summary"]["calls"]
