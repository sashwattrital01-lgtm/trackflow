"""Typed FastAPI service exposing TrackFlow offline catalog analytics."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.responses import JSONResponse

from trackflow import __version__
from trackflow.analytics import CatalogAnalytics
from trackflow.config import (
    DEFAULT_COMPARE_FROM,
    DEFAULT_COMPARE_TO,
    DEFAULT_REFERENCE_FROM,
    DEFAULT_REFERENCE_TO,
    Settings,
)
from trackflow.errors import TrackFlowError
from trackflow.models import (
    CohortGroupBy,
    CohortsResponse,
    CompareResponse,
    DistributionResponse,
    DriftResponse,
    ExportFormat,
    ExportResource,
    HealthResponse,
    MetaResponse,
    NumericMetric,
    QualityReportResponse,
    SortDir,
    SummaryResponse,
    TrackFilter,
    TrackSortBy,
    TracksResponse,
)


def _parse_filter_params(
    genre_top: Annotated[list[str] | None, Query(description="Filter by exact genre_top.")] = None,
    genre_group: Annotated[
        list[str] | None,
        Query(description="Filter by genre_group (includes 'Multi-Genre', 'Unlabeled')."),
    ] = None,
    subset: Annotated[
        list[Literal["small", "medium", "large"]] | None,
        Query(description="Filter by subset: small, medium, large."),
    ] = None,
    split: Annotated[
        list[Literal["training", "validation", "test"]] | None,
        Query(description="Filter by split: training, validation, test."),
    ] = None,
    license_family: Annotated[
        list[str] | None, Query(description="Filter by canonical license_family.")
    ] = None,
    album_type: Annotated[
        list[str] | None, Query(description="Filter by album_type.")
    ] = None,
    period_cohort: Annotated[
        list[str] | None,
        Query(description="early_launch, reference, comparison, or partial_2017."),
    ] = None,
    date_from: Annotated[
        date | None, Query(description="Inclusive track.date_created start.")
    ] = None,
    date_to: Annotated[date | None, Query(description="Inclusive track.date_created end.")] = None,
    min_duration_sec: Annotated[int | None, Query(ge=0, le=86_400)] = None,
    max_duration_sec: Annotated[int | None, Query(ge=0, le=86_400)] = None,
    min_bitrate_kbps: Annotated[float | None, Query(ge=0.0, le=2000.0)] = None,
    max_bitrate_kbps: Annotated[float | None, Query(ge=0.0, le=2000.0)] = None,
    min_listens: Annotated[int | None, Query(ge=0)] = None,
    q: Annotated[str | None, Query(max_length=120, description="Title/artist substring.")] = None,
    include_excluded: Annotated[bool, Query(description="Include excluded rows.")] = False,
    include_duplicates: Annotated[bool, Query(description="Include exact duplicates.")] = False,
) -> TrackFilter:
    return TrackFilter(
        genre_top=genre_top or [],
        genre_group=genre_group or [],
        subset=subset or [],
        split=split or [],
        license_family=license_family or [],
        album_type=album_type or [],
        period_cohort=period_cohort or [],
        date_from=date_from,
        date_to=date_to,
        min_duration_sec=min_duration_sec,
        max_duration_sec=max_duration_sec,
        min_bitrate_kbps=min_bitrate_kbps,
        max_bitrate_kbps=max_bitrate_kbps,
        min_listens=min_listens,
        q=q,
        include_excluded=include_excluded,
        include_duplicates=include_duplicates,
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create a configured TrackFlow FastAPI application instance."""
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine: CatalogAnalytics | None = None
        application.state.startup_error = None
        application.state.analytics = None
        try:
            engine = CatalogAnalytics(
                settings=cfg,
                verify_hashes=cfg.verify_hashes_on_startup,
            )
            application.state.analytics = engine
        except TrackFlowError as exc:
            # Keep app inspectable so /health and endpoints return explicit 503 JSON errors.
            application.state.startup_error = exc
        yield
        if engine is not None:
            engine.close()

    application = FastAPI(
        title="TrackFlow Analytics API",
        version=__version__,
        description=(
            "Auditable, offline-reproducible music catalog metadata analytics built from "
            "Free Music Archive (FMA rc1) CC BY 4.0 metadata. No media files or audio URLs."
        ),
        lifespan=lifespan,
    )
    application.state.settings = cfg

    @application.exception_handler(TrackFlowError)
    async def _domain_error_handler(_request: Request, exc: TrackFlowError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message, "details": exc.details}},
        )

    def get_analytics(request: Request) -> CatalogAnalytics:
        startup_error: TrackFlowError | None = getattr(request.app.state, "startup_error", None)
        if startup_error is not None:
            raise startup_error
        engine: CatalogAnalytics | None = getattr(request.app.state, "analytics", None)
        if engine is None:
            engine = CatalogAnalytics(settings=cfg, verify_hashes=cfg.verify_hashes_on_startup)
            request.app.state.analytics = engine
        return engine

    @application.get("/health", response_model=HealthResponse, tags=["system"])
    def health(
        engine: Annotated[CatalogAnalytics, Depends(get_analytics)],
    ) -> HealthResponse:
        return engine.health(recheck_hashes=True)

    @application.get("/v1/meta", response_model=MetaResponse, tags=["system"])
    def meta(
        engine: Annotated[CatalogAnalytics, Depends(get_analytics)],
    ) -> MetaResponse:
        return engine.meta()

    @application.get("/v1/quality", response_model=QualityReportResponse, tags=["analytics"])
    def quality(
        engine: Annotated[CatalogAnalytics, Depends(get_analytics)],
    ) -> QualityReportResponse:
        return engine.quality_report()

    @application.get("/v1/summary", response_model=SummaryResponse, tags=["analytics"])
    def summary(
        engine: Annotated[CatalogAnalytics, Depends(get_analytics)],
        filters: Annotated[TrackFilter, Depends(_parse_filter_params)],
    ) -> SummaryResponse:
        return engine.summary(filters=filters)

    @application.get("/v1/cohorts", response_model=CohortsResponse, tags=["analytics"])
    def cohorts(
        engine: Annotated[CatalogAnalytics, Depends(get_analytics)],
        filters: Annotated[TrackFilter, Depends(_parse_filter_params)],
        group_by: Annotated[CohortGroupBy, Query()] = "genre_group",
    ) -> CohortsResponse:
        return engine.cohorts(group_by=group_by, filters=filters)

    @application.get("/v1/distributions", response_model=DistributionResponse, tags=["analytics"])
    def distributions(
        engine: Annotated[CatalogAnalytics, Depends(get_analytics)],
        filters: Annotated[TrackFilter, Depends(_parse_filter_params)],
        metric: Annotated[NumericMetric, Query()] = "duration_sec",
        bins: Annotated[int, Query(ge=5, le=60)] = 20,
        scale: Annotated[str | None, Query(pattern="^(linear|log10_1p)$")] = None,
        clip_percentile: Annotated[float | None, Query(ge=0.5, le=1.0)] = None,
    ) -> DistributionResponse:
        return engine.distribution(
            metric=metric,
            bins=bins,
            filters=filters,
            scale=scale,
            clip_percentile=clip_percentile,
        )

    @application.get("/v1/compare", response_model=CompareResponse, tags=["analytics"])
    def compare(
        engine: Annotated[CatalogAnalytics, Depends(get_analytics)],
        a_label: Annotated[str, Query(max_length=60)] = "Slice A",
        b_label: Annotated[str | None, Query(max_length=60)] = None,
        a_genre_top: Annotated[list[str] | None, Query()] = None,
        a_genre_group: Annotated[list[str] | None, Query()] = None,
        a_subset: Annotated[list[Literal["small", "medium", "large"]] | None, Query()] = None,
        a_split: Annotated[list[Literal["training", "validation", "test"]] | None, Query()] = None,
        a_license_family: Annotated[list[str] | None, Query()] = None,
        a_album_type: Annotated[list[str] | None, Query()] = None,
        a_period_cohort: Annotated[list[str] | None, Query()] = None,
        a_date_from: Annotated[date | None, Query()] = None,
        a_date_to: Annotated[date | None, Query()] = None,
        a_min_duration_sec: Annotated[int | None, Query(ge=0, le=86_400)] = None,
        a_max_duration_sec: Annotated[int | None, Query(ge=0, le=86_400)] = None,
        b_genre_top: Annotated[list[str] | None, Query()] = None,
        b_genre_group: Annotated[list[str] | None, Query()] = None,
        b_subset: Annotated[list[Literal["small", "medium", "large"]] | None, Query()] = None,
        b_split: Annotated[list[Literal["training", "validation", "test"]] | None, Query()] = None,
        b_license_family: Annotated[list[str] | None, Query()] = None,
        b_album_type: Annotated[list[str] | None, Query()] = None,
        b_period_cohort: Annotated[list[str] | None, Query()] = None,
        b_date_from: Annotated[date | None, Query()] = None,
        b_date_to: Annotated[date | None, Query()] = None,
        b_min_duration_sec: Annotated[int | None, Query(ge=0, le=86_400)] = None,
        b_max_duration_sec: Annotated[int | None, Query(ge=0, le=86_400)] = None,
    ) -> CompareResponse:
        slice_a = TrackFilter(
            genre_top=a_genre_top or [],
            genre_group=a_genre_group or [],
            subset=a_subset or [],
            split=a_split or [],
            license_family=a_license_family or [],
            album_type=a_album_type or [],
            period_cohort=a_period_cohort or [],
            date_from=a_date_from,
            date_to=a_date_to,
            min_duration_sec=a_min_duration_sec,
            max_duration_sec=a_max_duration_sec,
        )
        slice_b = TrackFilter(
            genre_top=b_genre_top or [],
            genre_group=b_genre_group or [],
            subset=b_subset or [],
            split=b_split or [],
            license_family=b_license_family or [],
            album_type=b_album_type or [],
            period_cohort=b_period_cohort or [],
            date_from=b_date_from,
            date_to=b_date_to,
            min_duration_sec=b_min_duration_sec,
            max_duration_sec=b_max_duration_sec,
        )
        has_b_filter = any(
            [
                slice_b.genre_top,
                slice_b.genre_group,
                slice_b.subset,
                slice_b.split,
                slice_b.license_family,
                slice_b.album_type,
                slice_b.period_cohort,
                slice_b.date_from is not None,
                slice_b.date_to is not None,
                slice_b.min_duration_sec is not None,
                slice_b.max_duration_sec is not None,
            ]
        )
        resolved_b_label = b_label if b_label is not None else (
            "Slice B" if has_b_filter else "Baseline (Clean Catalog)"
        )
        return engine.compare(
            slice_a=slice_a,
            slice_b=slice_b,
            slice_a_label=a_label,
            slice_b_label=resolved_b_label,
        )

    @application.get("/v1/drift", response_model=DriftResponse, tags=["analytics"])
    def drift(
        engine: Annotated[CatalogAnalytics, Depends(get_analytics)],
        filters: Annotated[TrackFilter, Depends(_parse_filter_params)],
        reference_from: Annotated[date, Query()] = DEFAULT_REFERENCE_FROM,
        reference_to: Annotated[date, Query()] = DEFAULT_REFERENCE_TO,
        compare_from: Annotated[date, Query()] = DEFAULT_COMPARE_FROM,
        compare_to: Annotated[date, Query()] = DEFAULT_COMPARE_TO,
    ) -> DriftResponse:
        return engine.drift(
            reference_from=reference_from,
            reference_to=reference_to,
            compare_from=compare_from,
            compare_to=compare_to,
            filters=filters,
        )

    @application.get("/v1/tracks", response_model=TracksResponse, tags=["catalog"])
    def tracks(
        engine: Annotated[CatalogAnalytics, Depends(get_analytics)],
        filters: Annotated[TrackFilter, Depends(_parse_filter_params)],
        sort_by: Annotated[TrackSortBy, Query()] = "listens",
        sort_dir: Annotated[SortDir, Query()] = "desc",
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> TracksResponse:
        return engine.tracks(
            filters=filters,
            sort_by=sort_by,
            sort_dir=sort_dir,
            limit=limit,
            offset=offset,
        )

    @application.get("/v1/export/{resource}", tags=["export"])
    def export(
        resource: ExportResource,
        engine: Annotated[CatalogAnalytics, Depends(get_analytics)],
        filters: Annotated[TrackFilter, Depends(_parse_filter_params)],
        format: Annotated[ExportFormat, Query()] = "json",
        group_by: Annotated[CohortGroupBy, Query()] = "genre_group",
        metric: Annotated[NumericMetric, Query()] = "duration_sec",
        bins: Annotated[int, Query(ge=5, le=60)] = 20,
        reference_from: Annotated[date, Query()] = DEFAULT_REFERENCE_FROM,
        reference_to: Annotated[date, Query()] = DEFAULT_REFERENCE_TO,
        compare_from: Annotated[date, Query()] = DEFAULT_COMPARE_FROM,
        compare_to: Annotated[date, Query()] = DEFAULT_COMPARE_TO,
    ) -> Response:
        content, media_type, filename = engine.export_payload(
            resource,
            fmt=format,
            filters=filters,
            group_by=group_by,
            metric=metric,
            bins=bins,
            reference_from=reference_from,
            reference_to=reference_to,
            compare_from=compare_from,
            compare_to=compare_to,
        )
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    return application


app = create_app()
