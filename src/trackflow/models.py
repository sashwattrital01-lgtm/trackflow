"""Typed Pydantic v2 models defining TrackFlow's API contract."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from trackflow.errors import InvalidFilterError

CohortGroupBy = Literal[
    "genre_group",
    "genre_top",
    "year_created",
    "period_cohort",
    "subset",
    "split",
    "license_family",
    "duration_bucket",
    "album_type",
    "genre_status",
]

NumericMetric = Literal[
    "duration_sec",
    "bit_rate_kbps",
    "listens",
    "favorites",
    "comments",
    "interest",
    "release_lag_years",
    "track_tags_count",
]

TrackSortBy = Literal[
    "track_id",
    "date_created",
    "duration_sec",
    "bit_rate_kbps",
    "listens",
    "favorites",
    "comments",
    "interest",
    "title",
    "artist_name",
]

SortDir = Literal["asc", "desc"]
ExportFormat = Literal["json", "csv"]
ExportResource = Literal["cohorts", "drift", "distributions", "quality", "summary", "tracks"]


class TrackFilter(BaseModel):
    """Dynamic validated query filter shared across summary, cohort, distribution, and tracks."""

    model_config = ConfigDict(extra="forbid")

    genre_top: list[str] = Field(default_factory=list)
    genre_group: list[str] = Field(default_factory=list)
    subset: list[Literal["small", "medium", "large"]] = Field(default_factory=list)
    split: list[Literal["training", "validation", "test"]] = Field(default_factory=list)
    license_family: list[str] = Field(default_factory=list)
    album_type: list[str] = Field(default_factory=list)
    period_cohort: list[str] = Field(default_factory=list)
    date_from: date | None = None
    date_to: date | None = None
    min_duration_sec: int | None = Field(default=None, ge=0, le=86_400)
    max_duration_sec: int | None = Field(default=None, ge=0, le=86_400)
    min_bitrate_kbps: float | None = Field(default=None, ge=0.0, le=2000.0)
    max_bitrate_kbps: float | None = Field(default=None, ge=0.0, le=2000.0)
    min_listens: int | None = Field(default=None, ge=0)
    q: str | None = Field(default=None, max_length=120)
    include_excluded: bool = False
    include_duplicates: bool = False

    @model_validator(mode="after")
    def validate_ranges(self) -> TrackFilter:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise InvalidFilterError(
                "date_from must be less than or equal to date_to",
                details={"date_from": str(self.date_from), "date_to": str(self.date_to)},
            )
        if (
            self.min_duration_sec is not None
            and self.max_duration_sec is not None
            and self.min_duration_sec > self.max_duration_sec
        ):
            raise InvalidFilterError(
                "min_duration_sec must be less than or equal to max_duration_sec",
                details={
                    "min_duration_sec": self.min_duration_sec,
                    "max_duration_sec": self.max_duration_sec,
                },
            )
        if (
            self.min_bitrate_kbps is not None
            and self.max_bitrate_kbps is not None
            and self.min_bitrate_kbps > self.max_bitrate_kbps
        ):
            raise InvalidFilterError(
                "min_bitrate_kbps must be less than or equal to max_bitrate_kbps",
                details={
                    "min_bitrate_kbps": self.min_bitrate_kbps,
                    "max_bitrate_kbps": self.max_bitrate_kbps,
                },
            )
        return self


class HealthResponse(BaseModel):
    status: Literal["ok"]
    run_id: str
    schema_version: str
    dataset_version: str
    raw_rows: int
    clean_rows: int
    excluded_rows: int
    hashes_verified: bool


class FilterOptions(BaseModel):
    genre_top: list[str]
    genre_groups: list[str]
    subsets: list[str]
    splits: list[str]
    license_families: list[str]
    album_types: list[str]
    period_cohorts: list[str]
    date_min: date
    date_max: date
    duration_min_sec: int
    duration_max_sec: int
    bitrate_min_kbps: float
    bitrate_max_kbps: float
    cohort_group_by: list[str]
    numeric_metrics: list[str]


class MetaResponse(BaseModel):
    run_id: str
    schema_version: str
    dataset_version: str
    source: dict[str, str]
    units: dict[str, str]
    artifacts: dict[str, dict[str, Any]]
    row_counts: dict[str, int]
    default_drift_windows: dict[str, str]
    drift_thresholds: dict[str, float]
    filter_options: FilterOptions
    limitations: list[str]


class QualityFlagCount(BaseModel):
    flag: str
    category: Literal["exclusion", "duplicate_info", "warning"]
    count: int
    share_pct: float
    description: str


class MissingnessRow(BaseModel):
    column: str
    null_count: int
    null_pct: float
    note: str


class QualityReportResponse(BaseModel):
    run_id: str
    reconciliation: dict[str, int | bool]
    primary_exclusions: dict[str, int]
    flags: list[QualityFlagCount]
    missingness: list[MissingnessRow]
    genre_taxonomy: dict[str, Any]
    units_verified: dict[str, str]


class BreakdownRow(BaseModel):
    label: str
    track_count: int
    share_pct: float
    duration_p50_sec: float | None
    listens_p50: float | None


class YearlyGrowthRow(BaseModel):
    year_created: int
    track_count: int
    unique_artists: int
    unique_albums: int
    duration_p50_sec: float | None
    bitrate_p50_kbps: float | None
    listens_p50: float | None
    listens_mean: float | None
    single_top_genre_pct: float | None
    multi_genre_pct: float | None
    unlabeled_genre_pct: float | None
    permissive_license_pct: float | None


class SummaryResponse(BaseModel):
    run_id: str
    filters_applied: dict[str, Any]
    kpis: dict[str, Any]
    top_genres: list[BreakdownRow]
    licenses: list[BreakdownRow]
    subsets: list[BreakdownRow]
    yearly_growth: list[YearlyGrowthRow]


class CohortRow(BaseModel):
    cohort: str
    track_count: int
    share_pct: float
    unique_artists: int
    unique_albums: int
    total_duration_hours: float | None
    duration_mean_sec: float | None
    duration_p25_sec: float | None
    duration_p50_sec: float | None
    duration_p75_sec: float | None
    duration_p90_sec: float | None
    bitrate_mean_kbps: float | None
    bitrate_p50_kbps: float | None
    total_listens: int | None
    listens_mean: float | None
    listens_p50: float | None
    listens_p90: float | None
    total_favorites: int | None
    favorites_mean: float | None
    favorites_p50: float | None
    zero_listen_pct: float | None
    missing_date_recorded_pct: float | None
    single_top_genre_pct: float | None


class CohortsResponse(BaseModel):
    run_id: str
    query_id: str
    sql_file: str
    group_by: str
    filters_applied: dict[str, Any]
    units: dict[str, str]
    total_tracks: int
    rows: list[CohortRow]


class SummaryStats(BaseModel):
    count: int
    missing_count: int
    zero_count: int
    mean: float | None
    std: float | None
    min: float | None
    p05: float | None
    p25: float | None
    p50: float | None
    p75: float | None
    p90: float | None
    p95: float | None
    p99: float | None
    max: float | None
    iqr: float | None


class HistogramBin(BaseModel):
    bin_index: int
    edge_low: float
    edge_high: float
    transform_low: float
    transform_high: float
    count: int
    share: float


class DistributionResponse(BaseModel):
    run_id: str
    metric: str
    unit: str
    scale: str
    clip_percentile: float | None
    filters_applied: dict[str, Any]
    total_filtered_rows: int
    underflow_count: int
    overflow_count: int
    stats: SummaryStats
    bins: list[HistogramBin]


class SliceMetricComparison(BaseModel):
    metric: str
    unit: str
    slice_a_count: int
    slice_b_count: int
    slice_a_mean: float | None
    slice_b_mean: float | None
    slice_a_median: float | None
    slice_b_median: float | None
    mean_delta: float | None
    mean_delta_pct: float | None
    median_delta: float | None
    median_delta_pct: float | None
    cohens_d: float | None
    ks_statistic: float | None
    ks_pvalue: float | None
    wasserstein_1: float | None


class CompareResponse(BaseModel):
    run_id: str
    slice_a_label: str
    slice_b_label: str
    slice_a_filters: dict[str, Any]
    slice_b_filters: dict[str, Any]
    slice_a_kpis: dict[str, Any]
    slice_b_kpis: dict[str, Any]
    metrics: list[SliceMetricComparison]
    categorical_shifts: dict[str, dict[str, Any]]


class NumericDriftRow(BaseModel):
    feature: str
    unit: str
    transform: str
    reference_count: int
    compare_count: int
    reference_mean: float | None
    compare_mean: float | None
    reference_median: float | None
    compare_median: float | None
    median_shift: float | None
    iqr_ratio: float | None
    smd: float | None
    psi: float | None
    js_divergence: float | None
    ks_statistic: float | None
    ks_pvalue: float | None
    wasserstein_1: float | None
    severity: str


class CategoryShiftRow(BaseModel):
    category: str
    reference_count: int
    compare_count: int
    reference_share: float
    compare_share: float
    delta_pp: float


class CategoricalDriftRow(BaseModel):
    feature: str
    reference_count: int
    compare_count: int
    category_count: int
    psi: float | None
    js_divergence: float | None
    total_variation_distance: float | None
    severity: str
    categories: list[CategoryShiftRow]


class YearlyDriftPoint(BaseModel):
    year_created: int
    track_count: int
    duration_psi: float | None
    bitrate_psi: float | None
    listens_log_psi: float | None
    genre_group_psi: float | None
    license_family_psi: float | None
    single_top_genre_pct: float | None


class DriftResponse(BaseModel):
    run_id: str
    reference_window: dict[str, str]
    compare_window: dict[str, str]
    reference_tracks: int
    compare_tracks: int
    filters_applied: dict[str, Any]
    thresholds: dict[str, float]
    age_exposure_note: str
    numeric_features: list[NumericDriftRow]
    categorical_features: list[CategoricalDriftRow]
    yearly_trajectory: list[YearlyDriftPoint]


class TrackItem(BaseModel):
    track_id: int
    title: str | None
    artist_id: int
    artist_name: str
    album_id: int | None
    album_title: str | None
    album_type: str | None
    subset: str
    split: str
    date_created: date
    date_recorded: date | None
    duration_sec: int
    bit_rate_kbps: float | None
    listens: int
    favorites: int
    comments: int
    interest: int
    genre_top: str | None
    genre_group: str
    genre_status: str
    license_family: str
    period_cohort: str
    is_excluded: bool
    exclusion_reason: str | None


class TracksResponse(BaseModel):
    run_id: str
    total: int
    limit: int
    offset: int
    sort_by: str
    sort_dir: str
    filters_applied: dict[str, Any]
    items: list[TrackItem]
