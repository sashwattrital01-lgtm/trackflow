"""Offline analytical verification tests against committed TrackFlow artifacts."""

from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path

import pytest

from trackflow.analytics import CatalogAnalytics
from trackflow.config import Settings
from trackflow.errors import ArtifactIntegrityError, ArtifactMissingError, InvalidFilterError
from trackflow.models import TrackFilter


@pytest.fixture(scope="module")
def engine() -> CatalogAnalytics:
    eng = CatalogAnalytics(verify_hashes=True)
    yield eng
    eng.close()


def test_committed_artifacts_integrity_and_tamper_detection(tmp_path: Path) -> None:
    src = Settings().data_dir
    copy_dir = tmp_path / "data"
    copy_dir.mkdir()
    for name in ("catalog.parquet", "genres.parquet", "manifest.json", "evidence.json"):
        shutil.copy2(src / name, copy_dir / name)

    cfg = Settings(data_dir=copy_dir)
    ok = CatalogAnalytics(settings=cfg, verify_hashes=True)
    ok.close()

    # Tamper catalog bytes -> must fail visibly with ArtifactIntegrityError
    cat = copy_dir / "catalog.parquet"
    raw = bytearray(cat.read_bytes())
    raw[-1] ^= 0xFF
    cat.write_bytes(bytes(raw))
    with pytest.raises(ArtifactIntegrityError):
        CatalogAnalytics(settings=cfg, verify_hashes=True)

    # Remove catalog -> must fail visibly with ArtifactMissingError
    cat.unlink()
    with pytest.raises(ArtifactMissingError):
        CatalogAnalytics(settings=cfg, verify_hashes=True)


def test_sql_views_idempotent_and_reconciliation_exact(engine: CatalogAnalytics) -> None:
    before = engine.quality_report()
    engine._create_views()  # idempotent re-creation
    after = engine.quality_report()
    assert before.model_dump() == after.model_dump()

    rec = after.reconciliation
    assert rec["reconciles"] is True
    assert rec["raw_rows"] == 106_574
    assert rec["clean_rows"] == 106_302
    assert rec["excluded_rows"] == 272
    assert rec["primary_exclusions_sum"] == 272

    for group_by in ("subset", "period_cohort", "genre_group", "license_family", "duration_bucket"):
        coh = engine.cohorts(group_by=group_by)
        assert coh.total_tracks == 106_302
        assert sum(r.share_pct for r in coh.rows) == pytest.approx(100.0, abs=0.05)


def test_filters_sql_injection_safety_and_empty_slice(engine: CatalogAnalytics) -> None:
    rock = engine.summary(TrackFilter(genre_top=["Rock"], subset=["small"]))
    assert rock.kpis["track_count"] == 1000
    assert rock.kpis["unique_top_genres"] == 1

    # Literal string with SQL injection attempt returns zero rows safely and leaves views intact
    inj = engine.tracks(filters=TrackFilter(q="'; DROP TABLE catalog_all; --"))
    assert inj.total == 0
    assert inj.items == []
    assert engine.health(recheck_hashes=False).clean_rows == 106_302

    # Empty slice produces null metrics rather than NaN/errors
    empty_sum = engine.summary(TrackFilter(min_duration_sec=50_000))
    assert empty_sum.kpis["track_count"] == 0
    assert empty_sum.kpis["duration_p50_sec"] is None

    empty_dist = engine.distribution(
        metric="duration_sec",
        filters=TrackFilter(min_duration_sec=50_000),
    )
    assert empty_dist.total_filtered_rows == 0
    assert empty_dist.bins == []
    assert empty_dist.stats.mean is None

    with pytest.raises(InvalidFilterError):
        TrackFilter(date_from=date(2016, 1, 1), date_to=date(2015, 1, 1))
    with pytest.raises(InvalidFilterError):
        TrackFilter(min_duration_sec=300, max_duration_sec=100)
    with pytest.raises(InvalidFilterError):
        TrackFilter(min_bitrate_kbps=320.0, max_bitrate_kbps=128.0)


def test_include_excluded_and_duplicates_flags(engine: CatalogAnalytics) -> None:
    all_rows = engine.summary(TrackFilter(include_excluded=True))
    assert all_rows.kpis["track_count"] == 106_574
    assert all_rows.kpis["excluded_included_count"] == 272

    with_dups = engine.summary(TrackFilter(include_duplicates=True))
    # Only exact duplicates (not corrupt duration/bitrate/title) re-enter
    assert 106_302 < with_dups.kpis["track_count"] < 106_574


def test_live_analytics_matches_committed_evidence_snapshot(engine: CatalogAnalytics) -> None:
    ev = json.loads(engine.settings.evidence_path.read_text(encoding="utf-8"))
    assert engine.drift().model_dump(mode="json") == ev["drift"]
    assert engine.quality_report().model_dump(mode="json") == ev["quality"]
    assert engine.summary().model_dump(mode="json") == ev["summary"]
    assert engine.cohorts(group_by="period_cohort").model_dump(mode="json") == (
        ev["cohorts"]["period_cohort"]
    )


def test_compare_and_csv_formula_neutralization(engine: CatalogAnalytics) -> None:
    cmp = engine.compare(
        slice_a=TrackFilter(genre_top=["Rock"]),
        slice_b=TrackFilter(genre_top=["Electronic"]),
        slice_a_label="Rock",
        slice_b_label="Electronic",
    )
    assert cmp.slice_a_kpis["track_count"] == 14_172
    assert cmp.slice_b_kpis["track_count"] == 9_279
    by_metric = {m.metric: m for m in cmp.metrics}
    assert by_metric["duration_sec"].slice_a_median == pytest.approx(189.0)
    assert by_metric["duration_sec"].slice_b_median == pytest.approx(240.0)
    assert by_metric["duration_sec"].median_delta == pytest.approx(51.0)

    from trackflow.analytics import _neutralize_csv_cell

    assert _neutralize_csv_cell("=HYPERLINK('http://evil')") == "'=HYPERLINK('http://evil')"
    assert _neutralize_csv_cell("+cmd|'/C calc'") == "'+cmd|'/C calc'"
    assert _neutralize_csv_cell("@SUM(A1)") == "'@SUM(A1)"
    assert _neutralize_csv_cell(-12.5) == -12.5
    assert _neutralize_csv_cell("Normal Title") == "Normal Title"
