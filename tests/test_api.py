"""FastAPI contract, export, CLI, and failure-mode tests for TrackFlow."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from trackflow.config import Settings
from trackflow.service import app, create_app


def test_all_endpoints_happy_path_and_no_media() -> None:
    with TestClient(app) as client:
        r_health = client.get("/health")
        assert r_health.status_code == 200
        health = r_health.json()
        assert health["status"] == "ok"
        assert health["hashes_verified"] is True
        assert health["clean_rows"] == 106_302

        r_meta = client.get("/v1/meta")
        assert r_meta.status_code == 200
        meta = r_meta.json()
        assert meta["source"]["license"] == "CC BY 4.0"
        assert meta["source"]["media_included"].startswith("false")
        assert "Rock" in meta["filter_options"]["genre_top"]

        r_qual = client.get("/v1/quality")
        assert r_qual.status_code == 200
        assert r_qual.json()["reconciliation"]["reconciles"] is True

        r_sum = client.get("/v1/summary?genre_top=Rock&date_from=2013-01-01&date_to=2016-12-31")
        assert r_sum.status_code == 200
        assert r_sum.json()["kpis"]["track_count"] > 0

        r_coh = client.get("/v1/cohorts?group_by=license_family&subset=medium")
        assert r_coh.status_code == 200
        assert r_coh.json()["query_id"] == "cohort_summary_by_license_family"
        assert r_coh.json()["total_tracks"] == 16_995

        r_dist = client.get("/v1/distributions?metric=listens&bins=15")
        assert r_dist.status_code == 200
        dist = r_dist.json()
        assert dist["scale"] == "log10_1p"
        assert len(dist["bins"]) == 15

        r_cmp = client.get(
            "/v1/compare?a_genre_top=Rock&b_genre_top=Electronic&a_label=Rock&b_label=Electronic"
        )
        assert r_cmp.status_code == 200
        assert r_cmp.json()["slice_a_label"] == "Rock"
        assert r_cmp.json()["slice_b_label"] == "Electronic"

        r_drift = client.get("/v1/drift")
        assert r_drift.status_code == 200
        drift = r_drift.json()
        assert drift["reference_window"] == {"from": "2009-01-01", "to": "2012-12-31"}
        assert drift["compare_window"] == {"from": "2013-01-01", "to": "2016-12-31"}
        assert len(drift["yearly_trajectory"]) == 10

        r_tracks = client.get("/v1/tracks?limit=5&sort_by=listens&sort_dir=desc")
        assert r_tracks.status_code == 200
        tracks = r_tracks.json()
        assert tracks["total"] == 106_302
        assert len(tracks["items"]) == 5
        for item in tracks["items"]:
            assert not any("url" in k or "audio" in k or "mp3" in k for k in item)

        r_csv = client.get("/v1/export/cohorts?group_by=subset&format=csv")
        assert r_csv.status_code == 200
        assert r_csv.headers["content-type"].startswith("text/csv")
        lines = r_csv.text.strip().splitlines()
        assert len(lines) == 4  # header + small/medium/large

        r_json_exp = client.get("/v1/export/drift?format=json")
        assert r_json_exp.status_code == 200
        assert r_json_exp.json()["reference_tracks"] == drift["reference_tracks"]

        openapi = client.get("/openapi.json")
        assert openapi.status_code == 200
        assert "/v1/drift" in openapi.json()["paths"]


def test_validation_errors_return_422() -> None:
    with TestClient(app) as client:
        assert client.get("/v1/summary?date_from=2016-01-01&date_to=2012-01-01").status_code == 422
        assert (
            client.get("/v1/summary?min_duration_sec=500&max_duration_sec=100").status_code == 422
        )
        assert client.get("/v1/summary?subset=invalid").status_code == 422
        assert client.get("/v1/cohorts?group_by=nonexistent").status_code == 422
        assert client.get("/v1/distributions?metric=unknown").status_code == 422
        assert client.get("/v1/distributions?bins=200").status_code == 422
        assert client.get("/v1/tracks?limit=500").status_code == 422
        assert client.get("/v1/export/unknown").status_code == 422
        assert (
            client.get("/v1/drift?reference_from=2015-01-01&reference_to=2010-01-01").status_code
            == 422
        )


def test_missing_artifacts_return_503(tmp_path: Path) -> None:
    broken_app = create_app(Settings(data_dir=tmp_path / "empty_data"))
    with TestClient(broken_app) as client:
        resp = client.get("/health")
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "artifact_missing"
        assert client.get("/v1/summary").status_code == 503


def test_cli_verify_smoke() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "trackflow.cli", "verify"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert '"reconciles": true' in proc.stdout
    assert '"clean_rows": 106302' in proc.stdout
