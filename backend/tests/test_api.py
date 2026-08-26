"""API tests.

These drive the service the way the frontend does: create a build, poll it to
completion, then fetch the rendered result. The sample dataset from
`calltrees.engine.sampledata` is the fixture, so the expected tree is the same one
the README documents.

    python -m pytest tests/test_api.py -q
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

# The planted cascade in the sample data, as used throughout the README.
ANCHOR = "2026-07-20T12:00:00Z"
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

# The same search, widened to three hours before the anchor. That pulls in
# d003 -- a genuine call into the sink, far outside the linking window -- as a
# second tree, so the shape filters have two trees of different shape to
# choose between. Inside the narrow band the cascade is one tree: its two root
# calls overlap, so they are one episode rather than two.
WIDE_PARAMS = {**PARAMS, "start_time": "2026-07-20T08:55:00Z"}


@pytest.fixture(scope="module")
def records() -> list[dict]:
    return build_sample()


@pytest.fixture
def registry_file(tmp_path: Path, records: list[dict]) -> Path:
    """A registry with two presets over the SAME data under DIFFERENT key names.

    `plain` uses the default field names; `renamed` reads a copy whose keys
    have all been changed. Both must produce an identical tree -- that is the
    per-service FieldMap doing its job.
    """
    plain_path = tmp_path / "records.json"
    plain_path.write_text(json.dumps(records), encoding="utf-8")

    renamed = [
        {
            "id": row["call_id"],
            "a_number": row["caller"],
            "b_number": row["receiver"],
            "start_ts": row["start_time"],
            "end_ts": row["end_time"],
        }
        for row in records
    ]
    renamed_path = tmp_path / "renamed.json"
    renamed_path.write_text(json.dumps(renamed), encoding="utf-8")

    registry = {
        "providers": {
            "plain": {
                "description": "default field names",
                "source": {"type": "file", "path": str(plain_path)},
            },
            "renamed": {
                "description": "same rows, different field names",
                "source": {"type": "file", "path": str(renamed_path)},
                "fields": {
                    "call_id": "id",
                    "caller": "a_number",
                    "receiver": "b_number",
                    "start": "start_ts",
                    "end": "end_ts",
                },
            },
        }
    }
    path = tmp_path / "providers.json"
    path.write_text(json.dumps(registry), encoding="utf-8")
    return path


@pytest.fixture
def client(registry_file: Path, tmp_path: Path) -> TestClient:
    # Every config path is pinned inside the test's own tmp dir, at a file that
    # does not exist. That is what keeps these tests independent of whether the
    # developer running them happens to have a config/llm.json or a
    # config/scoring.json -- otherwise the suite passes or fails by machine.
    settings = Settings(
        registry_path=str(registry_file),
        llm_config_path=str(tmp_path / "no-llm-config.json"),
        scoring_config_path=str(tmp_path / "no-scoring-config.json"),
        identity_config_path=str(tmp_path / "no-identity-config.json"),
        transcripts_config_path=str(tmp_path / "no-transcripts-config.json"),
        max_workers=2,
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def run_to_completion(client: TestClient, payload: dict, timeout: float = 15.0) -> dict:
    created = client.post("/api/builds", json=payload)
    assert created.status_code == 202, created.text
    job_id = created.json()["id"]

    deadline = time.time() + timeout
    while time.time() < deadline:
        view = client.get(f"/api/builds/{job_id}").json()
        if view["status"] in ("done", "error"):
            view["id"] = job_id
            return view
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not finish within {timeout}s")


def _walk(tree: dict):
    """Every call node in one rendered tree, roots and all their descendants."""
    stack = list(tree["roots"])
    while stack:
        node = stack.pop()
        yield node
        stack.extend(node.get("children", []))


# --------------------------------------------------------------------------
# health and the registry
# --------------------------------------------------------------------------


def test_health_reports_the_registry(client: TestClient):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["providers"] == 2


def test_services_are_listed_without_secrets(client: TestClient):
    services = client.get("/api/providers").json()
    names = {entry["name"] for entry in services}
    assert names == {"plain", "renamed"}

    renamed = next(entry for entry in services if entry["name"] == "renamed")
    assert renamed["fields"]["caller"] == "a_number"
    # headers must never be exposed to the browser
    assert "headers" not in json.dumps(services)


# --------------------------------------------------------------------------
# building
# --------------------------------------------------------------------------


def test_build_from_a_service_produces_the_planted_cascade(client: TestClient):
    view = run_to_completion(client, {"provider": "plain", "params": PARAMS})

    assert view["status"] == "done", view["error"]
    assert view["summary"]["calls"] == 8
    assert view["summary"]["trees"] == 1      # two roots, one episode
    assert view["summary"]["roots"] == 2
    assert view["summary"]["roots_merged"] == 1
    assert view["summary"]["depth"] == 4
    assert view["metrics"]["calls"] == 8
    assert view["progress"], "expected progress lines"


def test_different_field_mappings_yield_identical_trees(client: TestClient):
    """The registry's whole purpose: same rows, different key names, same tree."""
    plain = run_to_completion(client, {"provider": "plain", "params": PARAMS})
    renamed = run_to_completion(client, {"provider": "renamed", "params": PARAMS})

    assert plain["status"] == renamed["status"] == "done"

    plain_tree = client.get(f"/api/builds/{plain['id']}/result?format=json").json()
    renamed_tree = client.get(f"/api/builds/{renamed['id']}/result?format=json").json()
    assert plain_tree == renamed_tree


def test_per_request_field_overrides(client: TestClient, tmp_path: Path, records):
    """A caller can correct one key without a new registry entry."""
    odd = [{**row, "caller": None, "originator": row["caller"]} for row in records]
    for row in odd:
        del row["caller"]
    path = tmp_path / "odd.json"
    path.write_text(json.dumps(odd), encoding="utf-8")

    view = run_to_completion(
        client,
        {
            "source": {"type": "file", "path": str(path)},
            "fields": {"caller": "originator"},
            "params": PARAMS,
        },
    )
    assert view["status"] == "done", view["error"]
    assert view["summary"]["calls"] == 8


def test_build_from_inline_records(client: TestClient, records):
    view = run_to_completion(client, {"records": records, "params": PARAMS})
    assert view["status"] == "done", view["error"]
    assert view["summary"]["calls"] == 8


def test_field_fallbacks_read_rows_of_two_shapes(client: TestClient):
    """One mapping, a feed that renamed its columns partway through.

    Half these rows use the old key names and half the new ones. Listing both
    per field is what lets a single build read the lot -- otherwise it takes
    two registry entries and two builds to see one cascade.
    """
    old = {"id": "c1", "calling_party": "+15550100002", "called_party": "+15550100001",
           "connect_time": "2026-07-20T12:00:00Z", "disconnect_time": "2026-07-20T12:02:00Z"}
    new = {"cdr_ref": "c2", "a_number": "+15550100004", "b_number": "+15550100002",
           "start_ts": "2026-07-20T11:50:00Z", "end_ts": "2026-07-20T11:56:00Z"}

    view = run_to_completion(client, {
        "records": [old, new],
        "fields": {
            "call_id": ["id", "cdr_ref"],
            "caller": ["calling_party", "a_number"],
            "receiver": ["called_party", "b_number"],
            "start": ["connect_time", "start_ts"],
            "end": ["disconnect_time", "end_ts"],
        },
        "params": PARAMS,
    })
    assert view["status"] == "done", view["error"]
    assert view["summary"]["calls"] == 2        # both shapes read, and they linked
    assert view["summary"]["depth"] == 2


def test_a_single_key_mapping_is_unaffected(client: TestClient):
    """The ordinary provider must not have to know fallbacks exist."""
    view = run_to_completion(client, {"provider": "renamed", "params": PARAMS})
    assert view["status"] == "done", view["error"]
    assert view["summary"]["calls"] == 8


def test_minimum_width_filters_the_bare_chain(client: TestClient):
    """Widened, the search finds the cascade and d003 alone; only one has width."""
    view = run_to_completion(
        client, {"provider": "plain", "params": {**WIDE_PARAMS, "minimal_tree_width": 2}}
    )
    assert view["status"] == "done", view["error"]
    assert view["summary"]["trees"] == 1
    assert view["summary"]["calls"] == 8       # the whole cascade, less lone d003
    assert view["summary"]["trees_filtered"] == 1


def test_minimum_layers_filters_the_shallow_tree(client: TestClient):
    view = run_to_completion(
        client, {"provider": "plain", "params": {**WIDE_PARAMS, "minimal_tree_layers": 2}}
    )
    assert view["status"] == "done", view["error"]
    assert view["summary"]["trees"] == 1
    assert view["summary"]["trees_filtered"] == 1


def test_shape_filters_default_to_off(client: TestClient):
    """Omitting them entirely must build exactly what it always did."""
    view = run_to_completion(client, {"provider": "plain", "params": WIDE_PARAMS})
    assert view["summary"]["trees"] == 2
    assert view["summary"]["trees_filtered"] == 0


def test_minimum_layers_above_max_layers_is_rejected_immediately(client: TestClient):
    """Unreachable thresholds are a 4xx, not a job that finishes empty."""
    created = client.post(
        "/api/builds",
        json={"provider": "plain",
              "params": {**PARAMS, "max_layers": 2, "minimal_tree_layers": 3}},
    )
    assert created.status_code == 400, created.text


def test_negative_thresholds_are_rejected_by_the_schema(client: TestClient):
    created = client.post(
        "/api/builds",
        json={"provider": "plain", "params": {**PARAMS, "minimal_tree_width": -1}},
    )
    assert created.status_code == 422, created.text


def test_a_maximum_call_length_drops_the_long_calls(client: TestClient):
    """The other end of minimal_call_length, and it reaches the forest."""
    whole = run_to_completion(client, {"provider": "plain", "params": PARAMS})
    assert whole["status"] == "done", whole["error"]

    calls = json.loads(
        client.get(f"/api/builds/{whole['id']}/result?format=json").text
    )
    longest = max(
        node["duration_sec"]
        for forest in calls["forests"]
        for tree in forest["trees"]
        for node in _walk(tree)
    )
    assert longest > 60, "the fixture needs a call long enough to filter out"

    capped = run_to_completion(
        client,
        {"provider": "plain",
         "params": {**PARAMS, "maximal_call_length": 60}},
    )
    assert capped["status"] == "done", capped["error"]
    assert capped["summary"]["calls"] < whole["summary"]["calls"]

    kept = json.loads(
        client.get(f"/api/builds/{capped['id']}/result?format=json").text
    )
    for forest in kept["forests"]:
        for tree in forest["trees"]:
            for node in _walk(tree):
                assert node["duration_sec"] <= 60, node["call_id"]
    # The ceiling travels with the result, so a page can say what was asked for.
    assert kept["meta"]["maximal_call_length"] == 60


def test_no_maximum_call_length_is_the_default(client: TestClient):
    """Omitting it must build exactly what it always did."""
    view = run_to_completion(client, {"provider": "plain", "params": PARAMS})
    result = json.loads(
        client.get(f"/api/builds/{view['id']}/result?format=json").text
    )
    assert result["meta"]["maximal_call_length"] == 0


def test_a_ceiling_below_the_floor_is_rejected_immediately(client: TestClient):
    """No call can be both, so it is a 4xx rather than an empty forest."""
    created = client.post(
        "/api/builds",
        json={"provider": "plain",
              "params": {**PARAMS, "minimal_call_length": 120,
                         "maximal_call_length": 60}},
    )
    assert created.status_code == 400, created.text


def test_a_negative_maximum_call_length_is_rejected_by_the_schema(
    client: TestClient,
):
    created = client.post(
        "/api/builds",
        json={"provider": "plain", "params": {**PARAMS, "maximal_call_length": -1}},
    )
    assert created.status_code == 422, created.text


def test_circle_restricts_trees_to_the_circle(client: TestClient):
    """phone_numbers_circle keeps only chains that stay inside the circle."""
    circle = ["+15550100002", "+15550100004", "+15550100007", "+15550100009"]
    view = run_to_completion(
        client,
        {"provider": "plain",
         "params": {**PARAMS, "phone_numbers_circle": circle}},
    )
    assert view["status"] == "done", view["error"]
    # Only c001's chain survives: 2->1, 4->2, 7->4, 9->7. The branches through
    # 3, 5, 6 and 8 leave the circle and are cut.
    assert view["summary"]["calls"] == 4
    assert view["summary"]["trees"] == 1


def test_circle_without_seeds_seeds_every_circle_number(client: TestClient):
    params = {**PARAMS, "phone_numbers_circle": ["+15550100002", "+15550100004"]}
    del params["phone_numbers_expansion"]
    view = run_to_completion(client, {"provider": "plain", "params": params})
    assert view["status"] == "done", view["error"]
    # 2 received c003 from 4 (in circle, in the root band); 4 received nothing
    # in-band. One tree of one call.
    assert view["summary"]["calls"] == 1


def test_no_seeds_and_no_circle_is_rejected_immediately(client: TestClient):
    params = {**PARAMS, "phone_numbers_expansion": []}
    created = client.post(
        "/api/builds", json={"provider": "plain", "params": params}
    )
    assert created.status_code == 400, created.text


def test_down_tree_walks_the_other_way(client: TestClient):
    """Seeded at the cascade's origin, a down-tree follows it forward.

    The range has to cover the origin call (11:30-11:38), not the up-tree's
    range -- root calls are those overlapping [start_time, end_time].
    """
    params = {
        **PARAMS,
        "start_time": "2026-07-20T11:29:00Z",
        "end_time": "2026-07-20T11:39:00Z",
        "is_tree_up": False,
        "phone_numbers_expansion": ["+15550100009"],
    }
    view = run_to_completion(client, {"provider": "plain", "params": params})

    assert view["status"] == "done", view["error"]
    assert view["summary"]["trees"] == 1
    assert view["summary"]["calls"] == 5
    assert view["summary"]["depth"] == 5


# --------------------------------------------------------------------------
# results
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fmt,content_type",
    [
        ("json", "application/json"),
        ("html", "text/html"),
        ("csv", "text/csv"),
        ("dot", "text/vnd.graphviz"),
        ("tree", "text/plain"),
        ("unicode", "text/plain"),
    ],
)
def test_every_format_renders(client: TestClient, fmt: str, content_type: str):
    view = run_to_completion(client, {"provider": "plain", "params": PARAMS})
    response = client.get(f"/api/builds/{view['id']}/result?format={fmt}")

    assert response.status_code == 200
    assert content_type in response.headers["content-type"]
    assert response.text.strip()


def test_html_result_is_self_contained(client: TestClient):
    """The offline guarantee: no external fetches in the rendered page."""
    view = run_to_completion(client, {"provider": "plain", "params": PARAMS})
    html = client.get(f"/api/builds/{view['id']}/result?format=html").text

    assert "<html" in html.lower()
    for forbidden in ("src=\"http", "href=\"http", "cdn.", "//fonts."):
        assert forbidden not in html, f"page reaches out via {forbidden!r}"


def test_html_ships_every_analysis_view(client: TestClient):
    """The viewer's analytical affordances must survive inlining.

    A cheap structural check, not a rendering test: it catches the viewer being
    swapped for a copy that lost the graph, the lineage trace or the gap
    labels. Behaviour is exercised against a real DOM separately.
    """
    view = run_to_completion(client, {"provider": "plain", "params": PARAMS})
    html = client.get(f"/api/builds/{view['id']}/result?format=html").text

    for name in ("tree", "graph", "timeline", "table"):
        assert f'data-view="{name}"' in html, f"the {name} view is missing"
    for marker in ("renderGraph", "gapOf", "treeWidth", "ancestry", "lineage"):
        assert marker in html, f"the viewer lost {marker}"


def test_html_result_honours_the_language(client: TestClient):
    """?lang= reaches the renderer, and brings the page's direction with it."""
    view = run_to_completion(client, {"provider": "plain", "params": PARAMS})

    english = client.get(f"/api/builds/{view['id']}/result?format=html").text
    hebrew = client.get(f"/api/builds/{view['id']}/result?format=html&lang=he").text

    assert '<html lang="en" dir="ltr">' in english
    assert '<html lang="he" dir="rtl">' in hebrew
    assert "עצי שיחות" in hebrew


def test_unknown_language_is_rejected(client: TestClient):
    view = run_to_completion(client, {"provider": "plain", "params": PARAMS})
    response = client.get(f"/api/builds/{view['id']}/result?format=html&lang=klingon")
    assert response.status_code == 422


def test_data_formats_ignore_the_language(client: TestClient):
    """Only the page has prose. CSV and JSON carry data, and must not change."""
    view = run_to_completion(client, {"provider": "plain", "params": PARAMS})

    for fmt in ("json", "csv", "dot", "tree"):
        plain = client.get(f"/api/builds/{view['id']}/result?format={fmt}").text
        translated = client.get(f"/api/builds/{view['id']}/result?format={fmt}&lang=he").text
        assert plain == translated, f"{fmt} changed with the language"


# --------------------------------------------------------------------------
# layer summaries (experimental)
# --------------------------------------------------------------------------


def test_summaries_are_off_and_advertised_as_such(client: TestClient):
    """The fixture points at no llm.json, so the feature must report itself
    unavailable -- that is what the UI keys its checkbox off."""
    health = client.get("/api/health").json()
    assert health["features"]["summaries"] is False


def test_asking_for_summaries_on_an_unconfigured_server_still_builds(client: TestClient):
    """The forest is the product. A server with no LLM must return the trees,
    not a 4xx or a failed job."""
    view = run_to_completion(
        client, {"provider": "plain", "params": PARAMS, "summarize": True})

    assert view["status"] == "done"
    assert view["metrics"]["calls"] > 0
    result = client.get(f"/api/builds/{view['id']}/result?format=json").json()
    assert "summaries" not in result           # nothing invented
    assert any("summaries" in line for line in view["progress"])  # but said so


def test_csv_carries_parent_links(client: TestClient):
    view = run_to_completion(client, {"provider": "plain", "params": PARAMS})
    csv = client.get(f"/api/builds/{view['id']}/result?format=csv").text
    assert "parent_call_id" in csv.splitlines()[0]


# --------------------------------------------------------------------------
# errors
# --------------------------------------------------------------------------


def test_unknown_service_is_rejected_immediately(client: TestClient):
    response = client.post(
        "/api/builds", json={"provider": "nope", "params": PARAMS}
    )
    assert response.status_code == 400
    assert "nope" in response.json()["detail"]


def test_must_name_exactly_one_data_source(client: TestClient):
    both = client.post(
        "/api/builds",
        json={"provider": "plain", "records": [], "params": PARAMS},
    )
    assert both.status_code == 422

    neither = client.post("/api/builds", json={"params": PARAMS})
    assert neither.status_code == 422


def test_invalid_params_are_rejected(client: TestClient):
    # Empty seeds are only valid alongside phone_numbers_circle; with neither,
    # the request is refused before any job exists. (Validated by TreeParams,
    # not the schema, since either field can satisfy the requirement -> 400.)
    response = client.post(
        "/api/builds",
        json={"provider": "plain", "params": {**PARAMS, "phone_numbers_expansion": []}},
    )
    assert response.status_code == 400
    assert "phone_numbers_circle" in response.json()["detail"]


def test_unreachable_source_fails_the_job_cleanly(client: TestClient):
    """A dead upstream is a failed job with a message, not a 500."""
    view = run_to_completion(
        client,
        {
            "source": {
                "type": "http",
                "url": "http://127.0.0.1:9/nothing",
                "timeout": 1.0,
                "max_retries": 0,
            },
            "params": PARAMS,
        },
    )
    assert view["status"] == "error"
    assert view["error"]

    result = client.get(f"/api/builds/{view['id']}/result?format=json")
    assert result.status_code == 409


def test_a_failed_build_is_logged_with_its_job_id(client: TestClient, caplog):
    """The investigation path: a job failure log carries the job_id and reason.

    That id is also stamped on the provider-error record emitted deep in the
    engine's worker threads, so one filter recovers the whole story in Elastic.
    """
    from calltrees.log import ContextFilter

    # In production ContextFilter lives on the real handler; caplog uses its
    # own, so add it here to see the same stamped job_id/request_id.
    caplog.handler.addFilter(ContextFilter())
    with caplog.at_level("INFO", logger="calltrees"):
        view = run_to_completion(
            client,
            {
                "source": {"type": "http", "url": "http://127.0.0.1:9/x",
                           "timeout": 1.0, "max_retries": 0},
                "params": PARAMS,
            },
        )
    assert view["status"] == "error"

    failed = [r for r in caplog.records if getattr(r, "event", None) == "job.failed"]
    assert failed, "expected a job.failed log record"
    assert failed[0].job_id == view["id"]

    provider = [
        r for r in caplog.records if getattr(r, "event", None) == "provider.unreachable"
    ]
    assert provider, "expected the provider error to be logged"
    # correlation reached the engine's worker thread
    assert provider[0].job_id == view["id"]


def test_result_before_completion_is_a_conflict(client: TestClient):
    created = client.post(
        "/api/builds", json={"provider": "plain", "params": PARAMS}
    ).json()
    response = client.get(f"/api/builds/{created['id']}/result?format=json")
    assert response.status_code in (200, 409)


def test_unknown_job_is_404(client: TestClient):
    assert client.get("/api/builds/deadbeef").status_code == 404
    assert client.get("/api/builds/deadbeef/result").status_code == 404


def test_job_can_be_forgotten(client: TestClient):
    view = run_to_completion(client, {"provider": "plain", "params": PARAMS})
    assert client.delete(f"/api/builds/{view['id']}").status_code == 204
    assert client.get(f"/api/builds/{view['id']}").status_code == 404


# --------------------------------------------------------------------------
# auth
# --------------------------------------------------------------------------


def test_api_key_is_enforced_when_configured(registry_file: Path):
    settings = Settings(registry_path=str(registry_file), api_key="s3cret")
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/providers").status_code == 401
        assert client.get("/api/health").status_code == 200  # probes stay open

        ok = client.get("/api/providers", headers={"X-API-Key": "s3cret"})
        assert ok.status_code == 200


# --------------------------------------------------------------------------
# provider pacing
# --------------------------------------------------------------------------


def test_builds_against_one_provider_share_a_limiter():
    """Concurrent builds must draw from ONE rate budget per provider.

    If each build paced itself, N parallel jobs against the same provider
    would collectively run at N times the intended rate and trip its limit.
    """
    from calltrees import FieldMap, SourceConfig
    from calltrees.api.schemas import BuildRequest
    from calltrees.builds.strategies import AdHocSourceStrategy, PresetStrategy
    from calltrees.registry import CdrProvider, ProviderCatalog

    def provider(name: str) -> CdrProvider:
        return CdrProvider(
            name=name,
            source=SourceConfig(type="http", url=f"https://{name}.internal/api"),
            fields=FieldMap(),
        )

    catalog = ProviderCatalog({"billing": provider("billing"), "acme": provider("acme")})
    strategy = PresetStrategy(catalog)

    def source_for(name: str):
        request = BuildRequest(provider=name, params=PARAMS)
        config = strategy.resolve(request)
        return strategy.create_source(request, config, progress=lambda _: None)

    first, second = source_for("billing"), source_for("billing")
    other = source_for("acme")

    assert first.limiter is second.limiter, "same provider must share pacing"
    assert first.limiter is not other.limiter, "providers must not share pacing"

    # Ad-hoc sources are one-off targets; each build paces itself.
    ad_hoc = AdHocSourceStrategy()
    request = BuildRequest(
        source={"type": "http", "url": "https://oneoff.internal/api"}, params=PARAMS
    )
    config = ad_hoc.resolve(request)
    one = ad_hoc.create_source(request, config, progress=lambda _: None)
    two = ad_hoc.create_source(request, config, progress=lambda _: None)
    assert one.limiter is not two.limiter


# --------------------------------------------------------------------------
# serving the UI
# --------------------------------------------------------------------------


def test_backend_serves_the_built_ui_when_present(registry_file: Path, tmp_path: Path):
    """`python src/main.py` alone gives API + UI on one port, once the UI is built."""
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html><body>calltrees ui</body></html>")

    settings = Settings(registry_path=str(registry_file), frontend_dir=str(dist))
    with TestClient(create_app(settings)) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "calltrees ui" in page.text
        # the API still wins under /api
        assert client.get("/api/health").json()["status"] == "ok"


def test_api_key_never_blocks_the_ui(registry_file: Path, tmp_path: Path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html></html>")

    settings = Settings(
        registry_path=str(registry_file), frontend_dir=str(dist), api_key="s3cret"
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/").status_code == 200          # UI open
        assert client.get("/api/providers").status_code == 401  # API guarded


# ---------------------------------------------------------------------------
# What the build is doing, part by part
# ---------------------------------------------------------------------------
# A build is one status covering up to five separate waits: the forest, then
# the scores, the cards, the words and the sentences, each a round trip to a
# different service. The forest lands first, so the screen looks finished while
# three services are still being asked -- and "running" says nothing about
# which. These pin the part that a reader acts on: that a part which was never
# asked and a part that was asked and failed are never the same state.


def test_a_plain_build_reports_the_one_part_it_has(client: TestClient):
    view = run_to_completion(client, {"provider": "plain", "params": PARAMS})

    assert list(view["phases"]) == ["trees"]
    assert view["phases"]["trees"]["state"] == "done"
    # The note is what a pill shows without opening the log.
    assert "call(s)" in view["phases"]["trees"]["note"]


def test_a_part_this_server_cannot_do_is_skipped_not_failed(client: TestClient):
    """No scoring service configured is not a scoring service that failed.

    Skipped means the forest is complete as it stands. Failed would mean
    something was asked and went unanswered, so what is missing might have been
    there -- reading the second as the first is how an outage becomes a
    finding.
    """
    view = run_to_completion(
        client,
        {"provider": "plain", "params": PARAMS, "score": True, "transcribe": True},
    )

    assert view["status"] == "done"
    assert list(view["phases"]) == ["trees", "scores", "transcripts"]
    for part in ("scores", "transcripts"):
        assert view["phases"][part]["state"] == "skipped"
        assert view["phases"][part]["note"] == "not configured on this server"


def test_parts_are_declared_before_they_run(client: TestClient):
    """Declared up front, so "still coming" is visible while the trees build.

    A part that only appeared once it started would leave a reader unable to
    tell a scoring pass that has not begun from one that has been and gone.
    """
    created = client.post(
        "/api/builds",
        json={"provider": "plain", "params": PARAMS, "score": True},
    )
    job_id = created.json()["id"]

    seen: list[str] = []
    deadline = time.time() + 15.0
    while time.time() < deadline:
        view = client.get(f"/api/builds/{job_id}").json()
        seen.extend(view.get("phases", {}))
        if view["status"] in ("done", "error"):
            break
        time.sleep(0.01)

    # However fast the build was, the finished snapshot names both parts.
    assert set(seen) >= {"trees", "scores"}
