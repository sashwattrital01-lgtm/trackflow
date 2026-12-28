"""DuckDB-backed read-only analytical query engine for TrackFlow."""

from __future__ import annotations

import csv
import io
import json
import math
import threading
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import numpy as np

from trackflow.config import (
    DEFAULT_COMPARE_FROM,
    DEFAULT_COMPARE_TO,
    DEFAULT_REFERENCE_FROM,
    DEFAULT_REFERENCE_TO,
    KNOWN_LIMITATIONS,
    PSI_HIGH_THRESHOLD,
    PSI_MODERATE_THRESHOLD,
    SQL_DIR,
    UNITS,
    Settings,
)
from trackflow.errors import ArtifactIntegrityError, ArtifactMissingError, InvalidFilterError
from trackflow.ingest import sha256_file
from trackflow.models import (
    BreakdownRow,
    CategoricalDriftRow,
    CohortGroupBy,
    CohortRow,
    CohortsResponse,
    CompareResponse,
    DistributionResponse,
    DriftResponse,
    FilterOptions,
    HealthResponse,
    MetaResponse,
    MissingnessRow,
    NumericDriftRow,
    NumericMetric,
    QualityFlagCount,
    QualityReportResponse,
    SliceMetricComparison,
    SortDir,
    SummaryResponse,
    TrackFilter,
    TrackItem,
    TrackSortBy,
    TracksResponse,
    YearlyDriftPoint,
    YearlyGrowthRow,
)
from trackflow.stats import (
    categorical_drift_metrics,
    cohens_d,
    compute_histogram,
    ks_asymptotic_pvalue,
    ks_statistic,
    numeric_drift_metrics,
    wasserstein_1d,
)

COHORT_SPECS: dict[str, tuple[str, str]] = {
    "genre_group": ("genre_group", "track_count DESC, cohort ASC"),
    "genre_top": ("genre_top", "track_count DESC, cohort ASC"),
    "year_created": ("year_created", "cohort ASC"),
    "period_cohort": (
        "period_cohort",
        "CASE cohort WHEN 'early_launch' THEN 1 WHEN 'reference' THEN 2 "
        "WHEN 'comparison' THEN 3 WHEN 'partial_2017' THEN 4 ELSE 5 END ASC",
    ),
    "subset": (
        "subset",
        "CASE cohort WHEN 'small' THEN 1 WHEN 'medium' THEN 2 WHEN 'large' THEN 3 ELSE 4 END ASC",
    ),
    "split": (
        "split",
        "CASE cohort WHEN 'training' THEN 1 WHEN 'validation' THEN 2 "
        "WHEN 'test' THEN 3 ELSE 4 END ASC",
    ),
    "license_family": ("license_family", "track_count DESC, cohort ASC"),
    "duration_bucket": (
        "duration_bucket",
        "CASE cohort WHEN 'invalid' THEN 0 WHEN '<60s' THEN 1 WHEN '60-179s' THEN 2 "
        "WHEN '180-299s' THEN 3 WHEN '300-599s' THEN 4 WHEN '600s+' THEN 5 ELSE 6 END ASC",
    ),
    "album_type": ("album_type", "track_count DESC, cohort ASC"),
    "genre_status": ("genre_status", "track_count DESC, cohort ASC"),
}

METRIC_SPECS: dict[str, tuple[str, str, float | None]] = {
    # metric: (default_scale, unit, default_clip_percentile)
    "duration_sec": ("linear", UNITS["duration_sec"], 0.99),
    "bit_rate_kbps": ("linear", UNITS["bit_rate_kbps"], None),
    "listens": ("log10_1p", UNITS["listens"], None),
    "favorites": ("log10_1p", UNITS["favorites"], None),
    "comments": ("log10_1p", UNITS["comments"], None),
    "interest": ("log10_1p", UNITS["interest"], None),
    "release_lag_years": ("linear", UNITS["release_lag_years"], 0.99),
    "track_tags_count": ("log10_1p", UNITS["track_tags_count"], None),
}

SORT_COLUMNS: dict[str, str] = {
    "track_id": "track_id",
    "date_created": "date_created",
    "duration_sec": "duration_sec",
    "bit_rate_kbps": "bit_rate_kbps",
    "listens": "listens",
    "favorites": "favorites",
    "comments": "comments",
    "interest": "interest",
    "title": "title",
    "artist_name": "artist_name",
}

DRIFT_NUMERIC_FEATURES: tuple[tuple[str, bool], ...] = (
    ("duration_sec", False),
    ("bit_rate_kbps", False),
    ("listens", True),
    ("favorites", True),
    ("comments", True),
    ("interest", True),
    ("track_tags_count", True),
)

DRIFT_CATEGORICAL_FEATURES: tuple[str, ...] = (
    "genre_group",
    "genre_status",
    "license_family",
    "album_type",
    "subset",
)

QUALITY_FLAG_META: list[tuple[str, str, str]] = [
    (
        "flag_zero_duration",
        "exclusion",
        "Tracks with duration_sec <= 0 (corrupt/missing length metadata).",
    ),
    (
        "flag_invalid_bitrate",
        "exclusion",
        "Tracks with raw bit_rate <= 0 (FMA -1 missing sentinel).",
    ),
    ("flag_blank_title", "exclusion", "Tracks with null or whitespace-only title."),
    (
        "is_exact_duplicate",
        "exclusion",
        "Extra rows sharing (artist_id, album_id, normalized title, duration_sec) "
        "with valid album_id; earliest track_id retained.",
    ),
    (
        "is_cross_album_duplicate",
        "duplicate_info",
        "Extra rows sharing (artist_id, normalized title, duration_sec) across albums "
        "(retained as valid releases/compilations; informational flag).",
    ),
    (
        "flag_short_excerpt",
        "warning",
        "Tracks with 0 < duration_sec < 30s (all occur in large subset; may include "
        "intros, field recordings, or FMA errata #8 excerpts).",
    ),
    (
        "flag_high_bitrate",
        "warning",
        "Tracks with bit_rate_kbps > 320 kbps (free-format/header quirks, max 448 kbps).",
    ),
    (
        "flag_long_duration",
        "warning",
        "Tracks longer than 3600 seconds (1 hour).",
    ),
    (
        "flag_future_release_date",
        "warning",
        "album.date_released after the 2017-05-09 FMA rc1 snapshot cutoff.",
    ),
    (
        "flag_recorded_after_created",
        "warning",
        "track.date_recorded later than track.date_created.",
    ),
    (
        "flag_pre_1900_recorded",
        "warning",
        "track.date_recorded earlier than 1900-01-01.",
    ),
    (
        "flag_missing_license",
        "warning",
        "Tracks with missing raw track.license value.",
    ),
    (
        "flag_missing_album_id",
        "warning",
        "Tracks where raw album.id == -1 sentinel (normalized to NULL).",
    ),
]

MISSINGNESS_COLUMNS: list[tuple[str, str]] = [
    ("title", "Normalized blank titles converted to NULL."),
    ("album_id", "FMA -1 sentinel converted to NULL."),
    ("album_title", "Missing album title."),
    ("album_type", "Unclassified release format."),
    ("album_tracks", "FMA -1 sentinel converted to NULL."),
    ("album_listens", "FMA -1 sentinel converted to NULL."),
    ("album_favorites", "FMA -1 sentinel converted to NULL."),
    ("album_date_released", "Release date not recorded in FMA."),
    ("date_recorded", "Original recording date sparsely populated upstream."),
    ("release_lag_years", "Unavailable when album_date_released is missing or out of range."),
    ("bit_rate_kbps", "FMA -1 sentinel converted to NULL (excluded from clean cohort)."),
    ("genre_top", "Null when multi-genre (2+ root genres) or unlabeled; never imputed."),
    ("language_code", "Sparsely populated upstream."),
    ("license_raw", "Mapped to 'Other / Unspecified' in license_family."),
    ("artist_location", "Free-text location omitted by artist."),
]


def _sql_quote_path(path: Path) -> str:
    return path.resolve().as_posix().replace("'", "''")


def _clean_num(val: Any) -> float | None:
    if val is None:
        return None
    f = float(val)
    return None if not math.isfinite(f) else f


def _clean_int(val: Any) -> int | None:
    if val is None:
        return None
    return int(val)


def _pct_delta(base: float | None, comp: float | None) -> float | None:
    if base is None or comp is None or base == 0.0:
        return None
    return round(((comp - base) / abs(base)) * 100.0, 2)


def _neutralize_csv_cell(value: Any) -> Any:
    """Prevent spreadsheet formula injection when exporting untrusted text metadata to CSV."""
    if isinstance(value, str) and value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _rows_to_csv(rows: list[dict[str, Any]], fieldnames: list[str] | None = None) -> str:
    buf = io.StringIO()
    cols = fieldnames or (list(rows[0].keys()) if rows else [])
    writer = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: _neutralize_csv_cell(row.get(k)) for k in cols})
    return buf.getvalue()


def _serialize_filters(filters: TrackFilter) -> dict[str, Any]:
    raw = filters.model_dump(mode="json")
    return {
        k: v
        for k, v in raw.items()
        if (isinstance(v, bool) and v)
        or (isinstance(v, list) and len(v) > 0)
        or (not isinstance(v, (bool, list)) and v is not None)
    }


def _build_where_clause(filters: TrackFilter) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if not filters.include_excluded:
        if filters.include_duplicates:
            clauses.append(
                "(NOT flag_zero_duration AND NOT flag_invalid_bitrate AND NOT flag_blank_title)"
            )
        else:
            clauses.append("NOT is_excluded")

    def _add_in(column: str, values: list[str]) -> None:
        if values:
            placeholders = ", ".join(["?"] * len(values))
            clauses.append(f"{column} IN ({placeholders})")
            params.extend(values)

    _add_in("genre_top", filters.genre_top)
    _add_in("genre_group", filters.genre_group)
    _add_in("subset", list(filters.subset))
    _add_in("split", list(filters.split))
    _add_in("license_family", filters.license_family)
    _add_in("album_type", filters.album_type)
    _add_in("period_cohort", filters.period_cohort)

    if filters.date_from is not None:
        clauses.append("date_created >= ?")
        params.append(filters.date_from)
    if filters.date_to is not None:
        clauses.append("date_created <= ?")
        params.append(filters.date_to)
    if filters.min_duration_sec is not None:
        clauses.append("duration_sec >= ?")
        params.append(filters.min_duration_sec)
    if filters.max_duration_sec is not None:
        clauses.append("duration_sec <= ?")
        params.append(filters.max_duration_sec)
    if filters.min_bitrate_kbps is not None:
        clauses.append("bit_rate_kbps >= ?")
        params.append(filters.min_bitrate_kbps)
    if filters.max_bitrate_kbps is not None:
        clauses.append("bit_rate_kbps <= ?")
        params.append(filters.max_bitrate_kbps)
    if filters.min_listens is not None:
        clauses.append("listens >= ?")
        params.append(filters.min_listens)
    if filters.q is not None and filters.q.strip():
        needle = f"%{filters.q.strip().lower()}%"
        clauses.append("(LOWER(COALESCE(title, '')) LIKE ? OR LOWER(artist_name) LIKE ?)")
        params.extend([needle, needle])

    where_sql = " AND ".join(clauses) if clauses else "TRUE"
    return where_sql, params


class CatalogAnalytics:
    """Thread-safe DuckDB analytical engine over verified offline Parquet artifacts."""

    def __init__(self, settings: Settings | None = None, *, verify_hashes: bool = True) -> None:
        self.settings = settings or Settings()
        self._lock = threading.Lock()
        self.manifest = self._load_manifest()
        self.hashes_verified = False
        if verify_hashes:
            self.verify_integrity()

        self._conn = duckdb.connect(database=":memory:")
        self._conn.execute("SET threads = 1;")
        self._create_views()
        self._filter_options = self._load_filter_options()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _load_manifest(self) -> dict[str, Any]:
        mp = self.settings.manifest_path
        if not mp.exists():
            raise ArtifactMissingError(
                f"Manifest not found: {mp.name}",
                details={"remediation": "Run `trackflow build` to generate offline artifacts."},
            )
        try:
            data = json.loads(mp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ArtifactIntegrityError(
                f"Corrupt manifest file: {mp.name}: {exc}",
            ) from exc
        for required_key in ("run_id", "schema_version", "dataset_version", "artifacts"):
            if required_key not in data:
                raise ArtifactIntegrityError(
                    f"Manifest missing required key: {required_key}",
                )
        return data

    def verify_integrity(self) -> dict[str, Any]:
        """Verify required artifacts exist and match SHA-256 checksums recorded in manifest."""
        manifest = self._load_manifest()
        artifacts: dict[str, Any] = manifest["artifacts"]
        for name in ("catalog.parquet", "genres.parquet"):
            if name not in artifacts:
                raise ArtifactIntegrityError(f"Manifest missing artifact entry: {name}")
            path = self.settings.data_dir / name
            if not path.exists():
                raise ArtifactMissingError(
                    f"Required offline artifact missing: {name}",
                    details={"remediation": "Run `trackflow build` or restore committed data/."},
                )
            expected_sha = str(artifacts[name]["sha256"]).lower()
            actual_sha = sha256_file(path).lower()
            if actual_sha != expected_sha:
                raise ArtifactIntegrityError(
                    f"SHA-256 mismatch for {name}",
                    details={"expected": expected_sha, "actual": actual_sha},
                )
            expected_size = int(artifacts[name]["size_bytes"])
            actual_size = path.stat().st_size
            if actual_size != expected_size:
                raise ArtifactIntegrityError(
                    f"Size mismatch for {name}",
                    details={"expected": expected_size, "actual": actual_size},
                )
        self.manifest = manifest
        self.hashes_verified = True
        return manifest

    def _create_views(self) -> None:
        sql_template = (SQL_DIR / "views.sql").read_text(encoding="utf-8")
        sql = sql_template.format(
            catalog_path=_sql_quote_path(self.settings.catalog_path),
            genres_path=_sql_quote_path(self.settings.genres_path),
        )
        # Re-running views.sql is strictly idempotent (CREATE OR REPLACE VIEW).
        self._conn.execute(sql)

    def _fetchall_dicts(self, query: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        with self._lock:
            cur = self._conn.execute(query, params or [])
            cols = [desc[0] for desc in cur.description]
            rows = cur.fetchall()
        return [dict(zip(cols, row, strict=True)) for row in rows]

    def _fetchone_dict(self, query: str, params: list[Any] | None = None) -> dict[str, Any]:
        rows = self._fetchall_dicts(query, params)
        return rows[0] if rows else {}

    def _fetch_array(
        self, column: str, where_sql: str, params: list[Any], *, not_null: bool = True
    ) -> np.ndarray:
        cond = f"({where_sql}) AND {column} IS NOT NULL" if not_null else where_sql
        sql = f"SELECT CAST({column} AS DOUBLE) FROM catalog_all WHERE {cond}"
        with self._lock:
            raw = self._conn.execute(sql, params).fetchnumpy()
        if not raw:
            return np.array([], dtype=np.float64)
        first_key = next(iter(raw))
        arr = np.asarray(raw[first_key], dtype=np.float64)
        return arr[np.isfinite(arr)] if not_null else arr

    def _fetch_category_counts(
        self, column: str, where_sql: str, params: list[Any]
    ) -> dict[str, int]:
        sql = (
            f"SELECT COALESCE(CAST({column} AS VARCHAR), 'Unknown') AS cat, COUNT(*) AS cnt "
            f"FROM catalog_all WHERE {where_sql} GROUP BY 1"
        )
        rows = self._fetchall_dicts(sql, params)
        return {str(r["cat"]): int(r["cnt"]) for r in rows}

    def _load_filter_options(self) -> FilterOptions:
        def _distinct(col: str) -> list[str]:
            rows = self._fetchall_dicts(
                f"SELECT DISTINCT CAST({col} AS VARCHAR) AS val FROM catalog_all "
                f"WHERE {col} IS NOT NULL ORDER BY 1 ASC"
            )
            return [str(r["val"]) for r in rows]

        bounds = self._fetchone_dict(
            """
            SELECT
                MIN(date_created) AS date_min,
                MAX(date_created) AS date_max,
                MIN(duration_sec) AS dur_min,
                MAX(duration_sec) AS dur_max,
                MIN(bit_rate_kbps) AS br_min,
                MAX(bit_rate_kbps) AS br_max
            FROM catalog_clean
            """
        )
        return FilterOptions(
            genre_top=_distinct("genre_top"),
            genre_groups=_distinct("genre_group"),
            subsets=["small", "medium", "large"],
            splits=["training", "validation", "test"],
            license_families=_distinct("license_family"),
            album_types=_distinct("album_type"),
            period_cohorts=["early_launch", "reference", "comparison", "partial_2017"],
            date_min=bounds["date_min"],
            date_max=bounds["date_max"],
            duration_min_sec=int(bounds["dur_min"]),
            duration_max_sec=int(bounds["dur_max"]),
            bitrate_min_kbps=float(bounds["br_min"]),
            bitrate_max_kbps=float(bounds["br_max"]),
            cohort_group_by=list(COHORT_SPECS.keys()),
            numeric_metrics=list(METRIC_SPECS.keys()),
        )

    def _validate_period_dates(
        self,
        reference_from: date,
        reference_to: date,
        compare_from: date,
        compare_to: date,
    ) -> None:
        if reference_from > reference_to:
            raise InvalidFilterError("reference_from must be <= reference_to")
        if compare_from > compare_to:
            raise InvalidFilterError("compare_from must be <= compare_to")

    def _compute_kpis(self, filters: TrackFilter) -> dict[str, Any]:
        where_sql, params = _build_where_clause(filters)
        row = self._fetchone_dict(
            f"""
            SELECT
                COUNT(*) AS track_count,
                COUNT(DISTINCT artist_id) AS unique_artists,
                COUNT(DISTINCT album_id) AS unique_albums,
                COUNT(DISTINCT genre_top) AS unique_top_genres,
                ROUND(SUM(duration_sec) / 3600.0, 2) AS total_duration_hours,
                ROUND(AVG(duration_sec), 2) AS duration_mean_sec,
                ROUND(QUANTILE_CONT(duration_sec, 0.25), 2) AS duration_p25_sec,
                ROUND(QUANTILE_CONT(duration_sec, 0.50), 2) AS duration_p50_sec,
                ROUND(QUANTILE_CONT(duration_sec, 0.75), 2) AS duration_p75_sec,
                ROUND(QUANTILE_CONT(bit_rate_kbps, 0.50), 2) AS bitrate_p50_kbps,
                ROUND(QUANTILE_CONT(bit_rate_kbps, 0.75) - QUANTILE_CONT(bit_rate_kbps, 0.25), 2)
                    AS bitrate_iqr_kbps,
                SUM(listens) AS total_listens,
                ROUND(QUANTILE_CONT(listens, 0.50), 2) AS listens_p50,
                ROUND(QUANTILE_CONT(listens, 0.90), 2) AS listens_p90,
                SUM(favorites) AS total_favorites,
                ROUND(QUANTILE_CONT(favorites, 0.50), 2) AS favorites_p50,
                SUM(CASE WHEN is_excluded THEN 1 ELSE 0 END) AS excluded_included_count,
                MIN(date_created) AS date_min,
                MAX(date_created) AS date_max,
                ROUND(SUM(CASE WHEN genre_top IS NOT NULL THEN 1 ELSE 0 END) * 100.0 /
                    NULLIF(COUNT(*), 0), 2) AS single_top_genre_pct
            FROM catalog_all
            WHERE {where_sql}
            """,
            params,
        )
        if not row or int(row["track_count"]) == 0:
            return {
                "track_count": 0,
                "unique_artists": 0,
                "unique_albums": 0,
                "unique_top_genres": 0,
                "total_duration_hours": 0.0,
                "duration_mean_sec": None,
                "duration_p25_sec": None,
                "duration_p50_sec": None,
                "duration_p75_sec": None,
                "bitrate_p50_kbps": None,
                "bitrate_iqr_kbps": None,
                "total_listens": 0,
                "listens_p50": None,
                "listens_p90": None,
                "total_favorites": 0,
                "favorites_p50": None,
                "excluded_included_count": 0,
                "date_min": None,
                "date_max": None,
                "single_top_genre_pct": None,
            }
        return {
            "track_count": int(row["track_count"]),
            "unique_artists": int(row["unique_artists"]),
            "unique_albums": int(row["unique_albums"]),
            "unique_top_genres": int(row["unique_top_genres"]),
            "total_duration_hours": _clean_num(row["total_duration_hours"]),
            "duration_mean_sec": _clean_num(row["duration_mean_sec"]),
            "duration_p25_sec": _clean_num(row["duration_p25_sec"]),
            "duration_p50_sec": _clean_num(row["duration_p50_sec"]),
            "duration_p75_sec": _clean_num(row["duration_p75_sec"]),
            "bitrate_p50_kbps": _clean_num(row["bitrate_p50_kbps"]),
            "bitrate_iqr_kbps": _clean_num(row["bitrate_iqr_kbps"]),
            "total_listens": int(row["total_listens"]),
            "listens_p50": _clean_num(row["listens_p50"]),
            "listens_p90": _clean_num(row["listens_p90"]),
            "total_favorites": int(row["total_favorites"]),
            "favorites_p50": _clean_num(row["favorites_p50"]),
            "excluded_included_count": int(row["excluded_included_count"]),
            "date_min": str(row["date_min"]) if row["date_min"] else None,
            "date_max": str(row["date_max"]) if row["date_max"] else None,
            "single_top_genre_pct": _clean_num(row["single_top_genre_pct"]),
        }

    def health(self, *, recheck_hashes: bool = True) -> HealthResponse:
        if recheck_hashes:
            self.verify_integrity()
        rc = self.manifest["row_counts"]
        return HealthResponse(
            status="ok",
            run_id=str(self.manifest["run_id"]),
            schema_version=str(self.manifest["schema_version"]),
            dataset_version=str(self.manifest["dataset_version"]),
            raw_rows=int(rc["raw_rows"]),
            clean_rows=int(rc["clean_rows"]),
            excluded_rows=int(rc["excluded_rows"]),
            hashes_verified=self.hashes_verified,
        )

    def meta(self) -> MetaResponse:
        return MetaResponse(
            run_id=str(self.manifest["run_id"]),
            schema_version=str(self.manifest["schema_version"]),
            dataset_version=str(self.manifest["dataset_version"]),
            source=dict(self.manifest["source"]),
            units=dict(UNITS),
            artifacts=dict(self.manifest["artifacts"]),
            row_counts=dict(self.manifest["row_counts"]),
            default_drift_windows=dict(self.manifest["default_drift_windows"]),
            drift_thresholds={
                "psi_moderate": PSI_MODERATE_THRESHOLD,
                "psi_high": PSI_HIGH_THRESHOLD,
            },
            filter_options=self._filter_options,
            limitations=list(KNOWN_LIMITATIONS),
        )

    def quality_report(self) -> QualityReportResponse:
        audit_sql = (SQL_DIR / "quality_audit.sql").read_text(encoding="utf-8")
        audit = self._fetchone_dict(audit_sql)
        raw_rows = int(audit["raw_rows"])
        clean_rows = int(audit["clean_rows"])
        excluded_rows = int(audit["excluded_rows"])

        prim_rows = self._fetchall_dicts(
            """
            SELECT exclusion_reason, COUNT(*) AS cnt
            FROM catalog_all
            WHERE is_excluded
            GROUP BY 1
            ORDER BY cnt DESC, 1 ASC
            """
        )
        primary_exclusions = {str(r["exclusion_reason"]): int(r["cnt"]) for r in prim_rows}
        flags = [
            QualityFlagCount(
                flag=flag_name,
                category=category,  # type: ignore[arg-type]
                count=int(audit[flag_name]),
                share_pct=round(int(audit[flag_name]) * 100.0 / raw_rows, 4) if raw_rows else 0.0,
                description=desc,
            )
            for flag_name, category, desc in QUALITY_FLAG_META
        ]

        null_exprs = ", ".join(
            f"SUM(CASE WHEN {col} IS NULL THEN 1 ELSE 0 END) AS miss_{col}"
            for col, _ in MISSINGNESS_COLUMNS
        )
        miss_row = self._fetchone_dict(f"SELECT {null_exprs} FROM catalog_all")
        missingness = [
            MissingnessRow(
                column=col,
                null_count=int(miss_row[f"miss_{col}"]),
                null_pct=round(int(miss_row[f"miss_{col}"]) * 100.0 / raw_rows, 3)
                if raw_rows
                else 0.0,
                note=note,
            )
            for col, note in MISSINGNESS_COLUMNS
        ]

        genre_stats = self._fetchone_dict(
            """
            SELECT
                COUNT(*) AS total_genres,
                SUM(CASE WHEN parent_id = 0 THEN 1 ELSE 0 END) AS root_genres,
                MAX(depth) AS max_depth
            FROM genres
            """
        )
        status_rows = self._fetchall_dicts(
            """
            SELECT genre_status, COUNT(*) AS cnt
            FROM catalog_all
            GROUP BY 1
            ORDER BY cnt DESC
            """
        )
        status_counts = {str(r["genre_status"]): int(r["cnt"]) for r in status_rows}
        multi_dist = self._fetchall_dicts(
            """
            SELECT top_genre_count, COUNT(*) AS cnt
            FROM catalog_all
            WHERE genre_status = 'multi_top'
            GROUP BY 1
            ORDER BY 1 ASC
            """
        )

        return QualityReportResponse(
            run_id=str(self.manifest["run_id"]),
            reconciliation={
                "raw_rows": raw_rows,
                "clean_rows": clean_rows,
                "excluded_rows": excluded_rows,
                "primary_exclusions_sum": sum(primary_exclusions.values()),
                "reconciles": (raw_rows == clean_rows + excluded_rows)
                and (excluded_rows == sum(primary_exclusions.values())),
            },
            primary_exclusions=primary_exclusions,
            flags=flags,
            missingness=missingness,
            genre_taxonomy={
                "total_genres": int(genre_stats["total_genres"]),
                "root_genres": int(genre_stats["root_genres"]),
                "max_depth": int(genre_stats["max_depth"]),
                "track_status_counts": status_counts,
                "multi_top_genre_cardinality": {
                    str(r["top_genre_count"]): int(r["cnt"]) for r in multi_dist
                },
            },
            units_verified={
                "track.duration": "seconds (int32, p50=216s ≈ 3m36s in raw rc1)",
                "track.bit_rate": "raw bps divided by 1000.0 -> kbps (mode 320 kbps; -1 -> NULL)",
                "album_sentinels": "-1 values in album.id, tracks, listens, favorites -> NULL",
            },
        )

    def _breakdown(
        self, column: str, where_sql: str, params: list[Any], *, limit: int = 20
    ) -> list[BreakdownRow]:
        sql = f"""
            WITH filtered AS (
                SELECT * FROM catalog_all WHERE {where_sql}
            ),
            tot AS (
                SELECT COUNT(*) AS n FROM filtered
            )
            SELECT
                COALESCE(CAST({column} AS VARCHAR), 'Unknown') AS label,
                COUNT(*) AS track_count,
                ROUND(COUNT(*) * 100.0 / NULLIF(MAX(tot.n), 0), 3) AS share_pct,
                ROUND(QUANTILE_CONT(duration_sec, 0.50), 2) AS duration_p50_sec,
                ROUND(QUANTILE_CONT(listens, 0.50), 2) AS listens_p50
            FROM filtered
            CROSS JOIN tot
            GROUP BY 1
            ORDER BY track_count DESC, label ASC
            LIMIT ?
        """
        rows = self._fetchall_dicts(sql, [*params, limit])
        return [
            BreakdownRow(
                label=str(r["label"]),
                track_count=int(r["track_count"]),
                share_pct=float(r["share_pct"]),
                duration_p50_sec=_clean_num(r["duration_p50_sec"]),
                listens_p50=_clean_num(r["listens_p50"]),
            )
            for r in rows
        ]

    def summary(self, filters: TrackFilter | None = None) -> SummaryResponse:
        flt = filters or TrackFilter()
        where_sql, params = _build_where_clause(flt)
        kpis = self._compute_kpis(flt)
        top_genres = self._breakdown("genre_group", where_sql, params, limit=20)
        licenses = self._breakdown("license_family", where_sql, params, limit=12)
        subsets = self._breakdown("subset", where_sql, params, limit=5)

        growth_sql = (SQL_DIR / "yearly_growth.sql").read_text(encoding="utf-8").format(
            where_clause=where_sql
        )
        growth_rows = self._fetchall_dicts(growth_sql, params)
        yearly_growth = [
            YearlyGrowthRow(
                year_created=int(r["year_created"]),
                track_count=int(r["track_count"]),
                unique_artists=int(r["unique_artists"]),
                unique_albums=int(r["unique_albums"]),
                duration_p50_sec=_clean_num(r["duration_p50_sec"]),
                bitrate_p50_kbps=_clean_num(r["bitrate_p50_kbps"]),
                listens_p50=_clean_num(r["listens_p50"]),
                listens_mean=_clean_num(r["listens_mean"]),
                single_top_genre_pct=_clean_num(r["single_top_genre_pct"]),
                multi_genre_pct=_clean_num(r["multi_genre_pct"]),
                unlabeled_genre_pct=_clean_num(r["unlabeled_genre_pct"]),
                permissive_license_pct=_clean_num(r["permissive_license_pct"]),
            )
            for r in growth_rows
        ]
        return SummaryResponse(
            run_id=str(self.manifest["run_id"]),
            filters_applied=_serialize_filters(flt),
            kpis=kpis,
            top_genres=top_genres,
            licenses=licenses,
            subsets=subsets,
            yearly_growth=yearly_growth,
        )

    def cohorts(
        self,
        *,
        group_by: CohortGroupBy = "genre_group",
        filters: TrackFilter | None = None,
    ) -> CohortsResponse:
        if group_by not in COHORT_SPECS:
            raise InvalidFilterError(
                f"Unsupported group_by cohort: {group_by}",
                details={"allowed": list(COHORT_SPECS.keys())},
            )
        flt = filters or TrackFilter()
        where_sql, params = _build_where_clause(flt)
        expr, order_by = COHORT_SPECS[group_by]
        sql = (
            (SQL_DIR / "cohort_summary.sql")
            .read_text(encoding="utf-8")
            .format(cohort_expr=expr, where_clause=where_sql, order_by=order_by)
        )
        raw_rows = self._fetchall_dicts(sql, params)
        rows = [
            CohortRow(
                cohort=str(r["cohort"]),
                track_count=int(r["track_count"]),
                share_pct=float(r["share_pct"] or 0.0),
                unique_artists=int(r["unique_artists"]),
                unique_albums=int(r["unique_albums"]),
                total_duration_hours=_clean_num(r["total_duration_hours"]),
                duration_mean_sec=_clean_num(r["duration_mean_sec"]),
                duration_p25_sec=_clean_num(r["duration_p25_sec"]),
                duration_p50_sec=_clean_num(r["duration_p50_sec"]),
                duration_p75_sec=_clean_num(r["duration_p75_sec"]),
                duration_p90_sec=_clean_num(r["duration_p90_sec"]),
                bitrate_mean_kbps=_clean_num(r["bitrate_mean_kbps"]),
                bitrate_p50_kbps=_clean_num(r["bitrate_p50_kbps"]),
                total_listens=_clean_int(r["total_listens"]),
                listens_mean=_clean_num(r["listens_mean"]),
                listens_p50=_clean_num(r["listens_p50"]),
                listens_p90=_clean_num(r["listens_p90"]),
                total_favorites=_clean_int(r["total_favorites"]),
                favorites_mean=_clean_num(r["favorites_mean"]),
                favorites_p50=_clean_num(r["favorites_p50"]),
                zero_listen_pct=_clean_num(r["zero_listen_pct"]),
                missing_date_recorded_pct=_clean_num(r["missing_date_recorded_pct"]),
                single_top_genre_pct=_clean_num(r["single_top_genre_pct"]),
            )
            for r in raw_rows
        ]
        return CohortsResponse(
            run_id=str(self.manifest["run_id"]),
            query_id=f"cohort_summary_by_{group_by}",
            sql_file="src/trackflow/sql/cohort_summary.sql",
            group_by=group_by,
            filters_applied=_serialize_filters(flt),
            units={
                "duration": UNITS["duration_sec"],
                "bitrate": UNITS["bit_rate_kbps"],
                "listens": UNITS["listens"],
                "favorites": UNITS["favorites"],
            },
            total_tracks=sum(r.track_count for r in rows),
            rows=rows,
        )

    def distribution(
        self,
        *,
        metric: NumericMetric = "duration_sec",
        bins: int = 20,
        filters: TrackFilter | None = None,
        scale: str | None = None,
        clip_percentile: float | None = None,
    ) -> DistributionResponse:
        if metric not in METRIC_SPECS:
            raise InvalidFilterError(
                f"Unsupported metric: {metric}",
                details={"allowed": list(METRIC_SPECS.keys())},
            )
        if not 5 <= bins <= 60:
            raise InvalidFilterError("bins must be between 5 and 60")
        default_scale, unit, default_clip = METRIC_SPECS[metric]
        chosen_scale = scale if scale is not None else default_scale
        if chosen_scale not in ("linear", "log10_1p"):
            raise InvalidFilterError("scale must be 'linear' or 'log10_1p'")
        chosen_clip = clip_percentile if clip_percentile is not None else (
            default_clip if chosen_scale == "linear" else None
        )
        if chosen_clip is not None and not 0.5 <= chosen_clip <= 1.0:
            raise InvalidFilterError("clip_percentile must be between 0.5 and 1.0")

        flt = filters or TrackFilter()
        where_sql, params = _build_where_clause(flt)
        total_row = self._fetchone_dict(
            f"SELECT COUNT(*) AS n FROM catalog_all WHERE {where_sql}", params
        )
        total_filtered = int(total_row["n"])
        values = self._fetch_array(metric, where_sql, params, not_null=True)
        hist = compute_histogram(
            values,
            bins=bins,
            scale=chosen_scale,
            clip_percentile=chosen_clip,
            total_rows=total_filtered,
        )
        return DistributionResponse(
            run_id=str(self.manifest["run_id"]),
            metric=metric,
            unit=unit,
            scale=chosen_scale,
            clip_percentile=chosen_clip,
            filters_applied=_serialize_filters(flt),
            total_filtered_rows=total_filtered,
            underflow_count=hist["underflow_count"],
            overflow_count=hist["overflow_count"],
            stats=hist["stats"],
            bins=hist["bins"],
        )

    def compare(
        self,
        *,
        slice_a: TrackFilter,
        slice_b: TrackFilter,
        slice_a_label: str = "Slice A",
        slice_b_label: str = "Slice B",
    ) -> CompareResponse:
        where_a, params_a = _build_where_clause(slice_a)
        where_b, params_b = _build_where_clause(slice_b)
        kpis_a = self._compute_kpis(slice_a)
        kpis_b = self._compute_kpis(slice_b)

        metrics_out: list[SliceMetricComparison] = []
        for col in ("duration_sec", "bit_rate_kbps", "listens", "favorites", "track_tags_count"):
            arr_a = self._fetch_array(col, where_a, params_a)
            arr_b = self._fetch_array(col, where_b, params_b)
            mean_a = float(np.mean(arr_a)) if arr_a.size else None
            mean_b = float(np.mean(arr_b)) if arr_b.size else None
            med_a = float(np.median(arr_a)) if arr_a.size else None
            med_b = float(np.median(arr_b)) if arr_b.size else None
            ks_val = ks_statistic(arr_a, arr_b)
            ks_p = ks_asymptotic_pvalue(ks_val, int(arr_a.size), int(arr_b.size))
            w1 = wasserstein_1d(arr_a, arr_b)
            d_val = cohens_d(arr_a, arr_b)
            metrics_out.append(
                SliceMetricComparison(
                    metric=col,
                    unit=UNITS[col],
                    slice_a_count=int(arr_a.size),
                    slice_b_count=int(arr_b.size),
                    slice_a_mean=round(mean_a, 4) if mean_a is not None else None,
                    slice_b_mean=round(mean_b, 4) if mean_b is not None else None,
                    slice_a_median=round(med_a, 4) if med_a is not None else None,
                    slice_b_median=round(med_b, 4) if med_b is not None else None,
                    mean_delta=round(mean_b - mean_a, 4)
                    if mean_a is not None and mean_b is not None
                    else None,
                    mean_delta_pct=_pct_delta(mean_a, mean_b),
                    median_delta=round(med_b - med_a, 4)
                    if med_a is not None and med_b is not None
                    else None,
                    median_delta_pct=_pct_delta(med_a, med_b),
                    cohens_d=round(d_val, 5) if d_val is not None else None,
                    ks_statistic=round(ks_val, 5) if ks_val is not None else None,
                    ks_pvalue=round(ks_p, 6) if ks_p is not None else None,
                    wasserstein_1=round(w1, 4) if w1 is not None else None,
                )
            )

        cat_shifts: dict[str, dict[str, Any]] = {}
        for col in ("genre_group", "license_family", "subset"):
            ca = self._fetch_category_counts(col, where_a, params_a)
            cb = self._fetch_category_counts(col, where_b, params_b)
            cat_shifts[col] = categorical_drift_metrics(ca, cb, top_n=10)

        return CompareResponse(
            run_id=str(self.manifest["run_id"]),
            slice_a_label=slice_a_label,
            slice_b_label=slice_b_label,
            slice_a_filters=_serialize_filters(slice_a),
            slice_b_filters=_serialize_filters(slice_b),
            slice_a_kpis=kpis_a,
            slice_b_kpis=kpis_b,
            metrics=metrics_out,
            categorical_shifts=cat_shifts,
        )

    def drift(
        self,
        *,
        reference_from: date = DEFAULT_REFERENCE_FROM,
        reference_to: date = DEFAULT_REFERENCE_TO,
        compare_from: date = DEFAULT_COMPARE_FROM,
        compare_to: date = DEFAULT_COMPARE_TO,
        filters: TrackFilter | None = None,
    ) -> DriftResponse:
        self._validate_period_dates(reference_from, reference_to, compare_from, compare_to)
        base_filter = (filters or TrackFilter()).model_copy(
            update={"date_from": None, "date_to": None, "period_cohort": []}
        )
        ref_filter = base_filter.model_copy(
            update={"date_from": reference_from, "date_to": reference_to}
        )
        cmp_filter = base_filter.model_copy(
            update={"date_from": compare_from, "date_to": compare_to}
        )
        where_ref, params_ref = _build_where_clause(ref_filter)
        where_cmp, params_cmp = _build_where_clause(cmp_filter)

        ref_n = int(
            self._fetchone_dict(
                f"SELECT COUNT(*) AS n FROM catalog_all WHERE {where_ref}", params_ref
            )["n"]
        )
        cmp_n = int(
            self._fetchone_dict(
                f"SELECT COUNT(*) AS n FROM catalog_all WHERE {where_cmp}", params_cmp
            )["n"]
        )

        ref_arrays: dict[str, np.ndarray] = {}
        numeric_rows: list[NumericDriftRow] = []
        for col, use_log in DRIFT_NUMERIC_FEATURES:
            ref_arr = self._fetch_array(col, where_ref, params_ref)
            cmp_arr = self._fetch_array(col, where_cmp, params_cmp)
            ref_arrays[col] = ref_arr
            res = numeric_drift_metrics(ref_arr, cmp_arr, log1p_transform=use_log)
            numeric_rows.append(
                NumericDriftRow(feature=col, unit=UNITS[col], **res)
            )

        ref_cats: dict[str, dict[str, int]] = {}
        cat_rows: list[CategoricalDriftRow] = []
        for col in DRIFT_CATEGORICAL_FEATURES:
            rc = self._fetch_category_counts(col, where_ref, params_ref)
            cc = self._fetch_category_counts(col, where_cmp, params_cmp)
            ref_cats[col] = rc
            res = categorical_drift_metrics(rc, cc, top_n=12)
            cat_rows.append(CategoricalDriftRow(feature=col, **res))

        # Yearly trajectory relative to the fixed reference window
        base_where, base_params = _build_where_clause(base_filter)
        years_rows = self._fetchall_dicts(
            f"""
            SELECT
                year_created,
                COUNT(*) AS track_count,
                ROUND(SUM(CASE WHEN genre_top IS NOT NULL THEN 1 ELSE 0 END) * 100.0 /
                    NULLIF(COUNT(*), 0), 2) AS single_top_genre_pct
            FROM catalog_all
            WHERE {base_where}
            GROUP BY 1
            ORDER BY 1 ASC
            """,
            base_params,
        )
        trajectory: list[YearlyDriftPoint] = []
        for yr in years_rows:
            y = int(yr["year_created"])
            yf = base_filter.model_copy(
                update={"date_from": date(y, 1, 1), "date_to": date(y, 12, 31)}
            )
            yw, yp = _build_where_clause(yf)
            dur_psi = numeric_drift_metrics(
                ref_arrays["duration_sec"], self._fetch_array("duration_sec", yw, yp)
            )["psi"]
            br_psi = numeric_drift_metrics(
                ref_arrays["bit_rate_kbps"], self._fetch_array("bit_rate_kbps", yw, yp)
            )["psi"]
            lis_psi = numeric_drift_metrics(
                ref_arrays["listens"],
                self._fetch_array("listens", yw, yp),
                log1p_transform=True,
            )["psi"]
            gg_psi = categorical_drift_metrics(
                ref_cats["genre_group"],
                self._fetch_category_counts("genre_group", yw, yp),
            )["psi"]
            lic_psi = categorical_drift_metrics(
                ref_cats["license_family"],
                self._fetch_category_counts("license_family", yw, yp),
            )["psi"]
            trajectory.append(
                YearlyDriftPoint(
                    year_created=y,
                    track_count=int(yr["track_count"]),
                    duration_psi=dur_psi,
                    bitrate_psi=br_psi,
                    listens_log_psi=lis_psi,
                    genre_group_psi=gg_psi,
                    license_family_psi=lic_psi,
                    single_top_genre_pct=_clean_num(yr["single_top_genre_pct"]),
                )
            )

        return DriftResponse(
            run_id=str(self.manifest["run_id"]),
            reference_window={
                "from": reference_from.isoformat(),
                "to": reference_to.isoformat(),
            },
            compare_window={
                "from": compare_from.isoformat(),
                "to": compare_to.isoformat(),
            },
            reference_tracks=ref_n,
            compare_tracks=cmp_n,
            filters_applied=_serialize_filters(base_filter),
            thresholds={
                "psi_moderate": PSI_MODERATE_THRESHOLD,
                "psi_high": PSI_HIGH_THRESHOLD,
            },
            age_exposure_note=(
                "Engagement features (listens, favorites, comments, interest) are cumulative "
                "totals as of 2017-05-09. Drift on those columns reflects both catalog shifts "
                "and shorter exposure windows for newer uploads."
            ),
            numeric_features=numeric_rows,
            categorical_features=cat_rows,
            yearly_trajectory=trajectory,
        )

    def tracks(
        self,
        *,
        filters: TrackFilter | None = None,
        sort_by: TrackSortBy = "listens",
        sort_dir: SortDir = "desc",
        limit: int = 50,
        offset: int = 0,
    ) -> TracksResponse:
        if sort_by not in SORT_COLUMNS:
            raise InvalidFilterError(f"Unsupported sort_by field: {sort_by}")
        if sort_dir not in ("asc", "desc"):
            raise InvalidFilterError("sort_dir must be 'asc' or 'desc'")
        if not 1 <= limit <= 200:
            raise InvalidFilterError("limit must be between 1 and 200")
        if offset < 0:
            raise InvalidFilterError("offset must be >= 0")

        flt = filters or TrackFilter()
        where_sql, params = _build_where_clause(flt)
        total = int(
            self._fetchone_dict(
                f"SELECT COUNT(*) AS n FROM catalog_all WHERE {where_sql}", params
            )["n"]
        )
        sort_col = SORT_COLUMNS[sort_by]
        direction = "ASC" if sort_dir == "asc" else "DESC"
        rows = self._fetchall_dicts(
            f"""
            SELECT
                track_id, title, artist_id, artist_name, album_id, album_title,
                album_type, subset, split, date_created, date_recorded,
                duration_sec, bit_rate_kbps, listens, favorites, comments, interest,
                genre_top, genre_group, genre_status, license_family, period_cohort,
                is_excluded, exclusion_reason
            FROM catalog_all
            WHERE {where_sql}
            ORDER BY {sort_col} {direction} NULLS LAST, track_id ASC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        )
        items = [
            TrackItem(
                track_id=int(r["track_id"]),
                title=r["title"],
                artist_id=int(r["artist_id"]),
                artist_name=str(r["artist_name"]),
                album_id=_clean_int(r["album_id"]),
                album_title=r["album_title"],
                album_type=r["album_type"],
                subset=str(r["subset"]),
                split=str(r["split"]),
                date_created=r["date_created"],
                date_recorded=r["date_recorded"],
                duration_sec=int(r["duration_sec"]),
                bit_rate_kbps=_clean_num(r["bit_rate_kbps"]),
                listens=int(r["listens"]),
                favorites=int(r["favorites"]),
                comments=int(r["comments"]),
                interest=int(r["interest"]),
                genre_top=r["genre_top"],
                genre_group=str(r["genre_group"]),
                genre_status=str(r["genre_status"]),
                license_family=str(r["license_family"]),
                period_cohort=str(r["period_cohort"]),
                is_excluded=bool(r["is_excluded"]),
                exclusion_reason=r["exclusion_reason"],
            )
            for r in rows
        ]
        return TracksResponse(
            run_id=str(self.manifest["run_id"]),
            total=total,
            limit=limit,
            offset=offset,
            sort_by=sort_by,
            sort_dir=sort_dir,
            filters_applied=_serialize_filters(flt),
            items=items,
        )

    def export_payload(
        self,
        resource: str,
        *,
        fmt: str = "json",
        filters: TrackFilter | None = None,
        group_by: CohortGroupBy = "genre_group",
        metric: NumericMetric = "duration_sec",
        bins: int = 20,
        reference_from: date = DEFAULT_REFERENCE_FROM,
        reference_to: date = DEFAULT_REFERENCE_TO,
        compare_from: date = DEFAULT_COMPARE_FROM,
        compare_to: date = DEFAULT_COMPARE_TO,
        max_rows: int | None = None,
    ) -> tuple[str, str, str]:
        """Return (content_text, media_type, filename) for JSON/CSV export of exact API outputs."""
        if fmt not in ("json", "csv"):
            raise InvalidFilterError("format must be 'json' or 'csv'")
        flt = filters or TrackFilter()
        cap = min(max_rows or self.settings.max_export_rows, self.settings.max_export_rows)

        if resource == "cohorts":
            obj = self.cohorts(group_by=group_by, filters=flt)
            rows = [r.model_dump(mode="json") for r in obj.rows]
            name = f"trackflow_cohorts_{group_by}"
        elif resource == "drift":
            obj = self.drift(
                reference_from=reference_from,
                reference_to=reference_to,
                compare_from=compare_from,
                compare_to=compare_to,
                filters=flt,
            )
            rows = [r.model_dump(mode="json") for r in obj.numeric_features]
            name = "trackflow_drift_numeric"
        elif resource == "distributions":
            obj = self.distribution(metric=metric, bins=bins, filters=flt)
            rows = [r.model_dump(mode="json") for r in obj.bins]
            name = f"trackflow_distribution_{metric}"
        elif resource == "quality":
            obj = self.quality_report()
            rows = [r.model_dump(mode="json") for r in obj.flags]
            name = "trackflow_quality_flags"
        elif resource == "summary":
            obj = self.summary(filters=flt)
            rows = [r.model_dump(mode="json") for r in obj.yearly_growth]
            name = "trackflow_yearly_growth"
        elif resource == "tracks":
            where_sql, params = _build_where_clause(flt)
            raw = self._fetchall_dicts(
                f"""
                SELECT
                    track_id, title, artist_id, artist_name, album_id, album_title,
                    album_type, subset, split, date_created, duration_sec, bit_rate_kbps,
                    listens, favorites, comments, interest, genre_top, genre_group,
                    genre_status, license_family, period_cohort, is_excluded, exclusion_reason
                FROM catalog_all
                WHERE {where_sql}
                ORDER BY track_id ASC
                LIMIT ?
                """,
                [*params, cap],
            )
            rows = [
                {
                    k: (v.isoformat() if isinstance(v, date) else v)
                    for k, v in r.items()
                }
                for r in raw
            ]
            obj_dict = {
                "run_id": str(self.manifest["run_id"]),
                "row_cap": cap,
                "returned_rows": len(rows),
                "filters_applied": _serialize_filters(flt),
                "items": rows,
            }
            if fmt == "json":
                return (
                    json.dumps(obj_dict, indent=2) + "\n",
                    "application/json",
                    "trackflow_tracks.json",
                )
            return _rows_to_csv(rows), "text/csv; charset=utf-8", "trackflow_tracks.csv"
        else:
            raise InvalidFilterError(
                f"Unsupported export resource: {resource}",
                details={
                    "allowed": ["cohorts", "drift", "distributions", "quality", "summary", "tracks"]
                },
            )

        if fmt == "json":
            return (
                json.dumps(obj.model_dump(mode="json"), indent=2) + "\n",
                "application/json",
                f"{name}.json",
            )
        return _rows_to_csv(rows), "text/csv; charset=utf-8", f"{name}.csv"
