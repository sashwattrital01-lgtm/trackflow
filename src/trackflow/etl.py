"""Deterministic ETL from verified FMA metadata archive to compact Parquet + manifest."""

from __future__ import annotations

import ast
import hashlib
import json
import re
import zipfile
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from trackflow import DATASET_VERSION, SCHEMA_VERSION
from trackflow.config import (
    DEFAULT_COMPARE_FROM,
    DEFAULT_COMPARE_TO,
    DEFAULT_REFERENCE_FROM,
    DEFAULT_REFERENCE_TO,
    FMA_ARCHIVE_FILENAME,
    FMA_ARCHIVE_SHA1,
    FMA_ARCHIVE_SIZE_BYTES,
    FMA_MEMBER_GENRES,
    FMA_MEMBER_TRACKS,
    FMA_SNAPSHOT_DATE,
    SOURCE_ATTRIBUTION,
    UNITS,
    Settings,
)
from trackflow.errors import ArtifactIntegrityError
from trackflow.ingest import sha256_file, verify_archive, verify_zip_member_checksums

REQUIRED_TRACK_COLUMNS: tuple[tuple[str, str], ...] = (
    ("album", "favorites"),
    ("album", "id"),
    ("album", "listens"),
    ("album", "title"),
    ("album", "tracks"),
    ("album", "type"),
    ("album", "date_released"),
    ("artist", "id"),
    ("artist", "location"),
    ("artist", "name"),
    ("set", "split"),
    ("set", "subset"),
    ("track", "bit_rate"),
    ("track", "comments"),
    ("track", "date_created"),
    ("track", "date_recorded"),
    ("track", "duration"),
    ("track", "favorites"),
    ("track", "genre_top"),
    ("track", "genres"),
    ("track", "genres_all"),
    ("track", "interest"),
    ("track", "language_code"),
    ("track", "license"),
    ("track", "listens"),
    ("track", "number"),
    ("track", "tags"),
    ("track", "title"),
)

REQUIRED_GENRE_COLUMNS: tuple[str, ...] = ("#tracks", "parent", "title", "top_level")

_WHITESPACE_RE = re.compile(r"\s+")
_SNAPSHOT_TS = pd.Timestamp(FMA_SNAPSHOT_DATE)
_MIN_VALID_RECORD_DATE = pd.Timestamp("1900-01-01")


def normalize_text(value: object) -> str | None:
    """Trim string values and convert empty/null tokens to None."""
    if value is None or pd.isna(value):
        return None
    cleaned = _WHITESPACE_RE.sub(" ", str(value).strip())
    return cleaned if cleaned else None


def normalize_title_key(value: object) -> str:
    """Lowercase whitespace-collapsed title key used for duplicate detection."""
    norm = normalize_text(value)
    return norm.lower() if norm is not None else ""


def normalize_license_family(raw: str | None) -> str:
    """Map FMA's 113 raw license strings deterministically onto canonical families."""
    if raw is None or pd.isna(raw):
        return "Other / Unspecified"
    text = _WHITESPACE_RE.sub(" ", str(raw).strip().lower())
    if not text:
        return "Other / Unspecified"
    if "cc0" in text or "public domain" in text:
        return "CC0 / Public Domain"
    if "attribution" not in text:
        return "Other / Unspecified"
    has_nc = "noncommercial" in text or "non-commercial" in text
    has_sa = "share alike" in text or "sharealike" in text
    has_nd = (
        "noderivatives" in text
        or "no derivative works" in text
        or "noderivs" in text
        or "no-derivatives" in text
    )
    if has_nc and has_nd:
        return "CC BY-NC-ND"
    if has_nc and has_sa:
        return "CC BY-NC-SA"
    if has_nc:
        return "CC BY-NC"
    if has_nd:
        return "CC BY-ND"
    if has_sa:
        return "CC BY-SA"
    return "CC BY"


def parse_int_list(raw: object) -> list[int]:
    """Safely parse FMA Python-list string fields (e.g. '[21, 25]') into sorted unique ints."""
    if raw is None or pd.isna(raw):
        return []
    text = str(raw).strip()
    if not text or text == "[]":
        return []
    parsed = ast.literal_eval(text)
    if not isinstance(parsed, list):
        raise ArtifactIntegrityError(f"Expected list literal in metadata field, got: {text[:60]}")
    return sorted({int(x) for x in parsed})


def parse_tag_count(raw: object) -> int:
    """Count tags in FMA Python-list string field."""
    if raw is None or pd.isna(raw):
        return 0
    text = str(raw).strip()
    if not text or text == "[]":
        return 0
    parsed = ast.literal_eval(text)
    if not isinstance(parsed, list):
        raise ArtifactIntegrityError(f"Expected list literal in tags field, got: {text[:60]}")
    return len(parsed)


def assign_duration_bucket(duration_sec: int) -> str:
    """Assign deterministic duration cohort bucket."""
    if duration_sec <= 0:
        return "invalid"
    if duration_sec < 60:
        return "<60s"
    if duration_sec < 180:
        return "60-179s"
    if duration_sec < 300:
        return "180-299s"
    if duration_sec < 600:
        return "300-599s"
    return "600s+"


def assign_period_cohort(year_created: int) -> str:
    """Assign explicit period cohort relative to balanced full-year reference/compare windows."""
    if DEFAULT_REFERENCE_FROM.year <= year_created <= DEFAULT_REFERENCE_TO.year:
        return "reference"
    if DEFAULT_COMPARE_FROM.year <= year_created <= DEFAULT_COMPARE_TO.year:
        return "comparison"
    if year_created < DEFAULT_REFERENCE_FROM.year:
        return "early_launch"
    return "partial_2017"


def build_genres_frame(raw_genres: pd.DataFrame) -> pd.DataFrame:
    """Validate and enrich FMA genres taxonomy with depth and top-level title."""
    missing = [col for col in REQUIRED_GENRE_COLUMNS if col not in raw_genres.columns]
    if missing:
        raise ArtifactIntegrityError(
            "genres.csv schema missing required columns",
            details={"missing_columns": missing},
        )
    if not raw_genres.index.is_unique:
        raise ArtifactIntegrityError("genres.csv contains duplicate genre_id values")

    parent_map = {int(gid): int(p) for gid, p in raw_genres["parent"].items()}
    top_map = {int(gid): int(t) for gid, t in raw_genres["top_level"].items()}
    title_map = {int(gid): str(t).strip() for gid, t in raw_genres["title"].items()}

    missing_parents = sorted({p for p in parent_map.values() if p != 0 and p not in parent_map})
    if missing_parents:
        raise ArtifactIntegrityError(
            "genres.csv has orphan parent genre references",
            details={"missing_parents": missing_parents},
        )

    def _depth(gid: int) -> int:
        depth = 0
        seen: set[int] = set()
        curr = gid
        while parent_map[curr] != 0:
            if curr in seen:
                raise ArtifactIntegrityError(f"Cycle detected in genre hierarchy at {gid}")
            seen.add(curr)
            curr = parent_map[curr]
            depth += 1
        return depth

    rows = []
    for gid in sorted(int(x) for x in raw_genres.index):
        top_id = top_map[gid]
        if top_id not in title_map:
            raise ArtifactIntegrityError(
                f"Genre {gid} references unknown top_level {top_id}"
            )
        rows.append(
            {
                "genre_id": gid,
                "title": title_map[gid],
                "parent_id": parent_map[gid],
                "top_level_id": top_id,
                "top_level_title": title_map[top_id],
                "depth": _depth(gid),
                "fma_listed_track_count": int(raw_genres.loc[gid, "#tracks"]),
            }
        )
    df = pd.DataFrame(rows)
    df["genre_id"] = df["genre_id"].astype("int32")
    df["parent_id"] = df["parent_id"].astype("int32")
    df["top_level_id"] = df["top_level_id"].astype("int32")
    df["depth"] = df["depth"].astype("int16")
    df["fma_listed_track_count"] = df["fma_listed_track_count"].astype("int32")
    return df


def build_catalog_frame(raw_tracks: pd.DataFrame, genres_df: pd.DataFrame) -> pd.DataFrame:
    """Transform, validate, normalize, deduplicate, and flag FMA tracks metadata."""
    missing = [col for col in REQUIRED_TRACK_COLUMNS if col not in raw_tracks.columns]
    if missing:
        raise ArtifactIntegrityError(
            "tracks.csv schema missing required columns",
            details={"missing_columns": [f"{a}.{b}" for a, b in missing]},
        )
    if not raw_tracks.index.is_unique:
        raise ArtifactIntegrityError("tracks.csv contains duplicate track_id index values")

    # Sort deterministically by track_id so "keep lowest track_id" dedup and outputs are stable.
    tracks = raw_tracks.sort_index(kind="mergesort")
    gid_to_top = dict(
        zip(genres_df["genre_id"].tolist(), genres_df["top_level_id"].tolist(), strict=True)
    )

    track_ids = tracks.index.astype("int32").to_numpy()
    title_clean = tracks[("track", "title")].map(normalize_text)
    title_norm = tracks[("track", "title")].map(normalize_title_key)

    artist_id = pd.to_numeric(tracks[("artist", "id")], errors="raise").astype("int32")
    artist_name = tracks[("artist", "name")].map(normalize_text).fillna("Unknown Artist")
    artist_location = tracks[("artist", "location")].map(normalize_text)

    # Convert FMA -1 sentinels to nullable values rather than distorting counts/aggregates.
    album_id_raw = pd.to_numeric(tracks[("album", "id")], errors="raise").astype("int64")
    album_id_valid = album_id_raw > 0
    album_id = album_id_raw.where(album_id_valid, pd.NA).astype("Int32")

    album_title = tracks[("album", "title")].map(normalize_text)
    album_type = tracks[("album", "type")].map(normalize_text)

    album_tracks_raw = pd.to_numeric(tracks[("album", "tracks")], errors="raise").astype("int64")
    album_tracks = album_tracks_raw.where(album_tracks_raw >= 0, pd.NA).astype("Int32")

    album_listens_raw = pd.to_numeric(tracks[("album", "listens")], errors="raise").astype("int64")
    album_listens = album_listens_raw.where(album_listens_raw >= 0, pd.NA).astype("Int64")

    album_favorites_raw = pd.to_numeric(tracks[("album", "favorites")], errors="raise").astype(
        "int64"
    )
    album_favorites = album_favorites_raw.where(album_favorites_raw >= 0, pd.NA).astype("Int32")

    dc_ts = pd.to_datetime(tracks[("track", "date_created")], errors="coerce")
    if dc_ts.isna().any():
        raise ArtifactIntegrityError(
            "tracks.csv contains unparseable or null track.date_created values",
            details={"invalid_count": int(dc_ts.isna().sum())},
        )
    dr_ts = pd.to_datetime(tracks[("track", "date_recorded")], errors="coerce")
    ar_ts = pd.to_datetime(tracks[("album", "date_released")], errors="coerce")

    valid_ar = ar_ts.notna() & (ar_ts >= _MIN_VALID_RECORD_DATE) & (ar_ts <= _SNAPSHOT_TS)
    release_lag = ((dc_ts - ar_ts).dt.days / 365.25).where(valid_ar, np.nan).round(4)

    duration_sec = pd.to_numeric(tracks[("track", "duration")], errors="raise").astype("int32")
    bit_rate_bps = pd.to_numeric(tracks[("track", "bit_rate")], errors="raise").astype("int64")
    bit_rate_valid = bit_rate_bps > 0
    bit_rate_kbps = (bit_rate_bps / 1000.0).where(bit_rate_valid, np.nan).round(3)

    listens = pd.to_numeric(tracks[("track", "listens")], errors="raise").astype("int64")
    favorites = pd.to_numeric(tracks[("track", "favorites")], errors="raise").astype("int32")
    comments = pd.to_numeric(tracks[("track", "comments")], errors="raise").astype("int32")
    interest = pd.to_numeric(tracks[("track", "interest")], errors="raise").astype("int64")
    track_number = pd.to_numeric(tracks[("track", "number")], errors="raise").astype("int32")
    if (listens < 0).any() or (favorites < 0).any() or (comments < 0).any() or (interest < 0).any():
        raise ArtifactIntegrityError("Negative engagement counts detected in tracks.csv")

    subset = tracks[("set", "subset")].map(normalize_text).astype("string")
    split = tracks[("set", "split")].map(normalize_text).astype("string")
    invalid_subsets = sorted(set(subset.dropna().unique()) - {"small", "medium", "large"})
    invalid_splits = sorted(set(split.dropna().unique()) - {"training", "validation", "test"})
    if invalid_subsets or invalid_splits:
        raise ArtifactIntegrityError(
            "Unexpected subset or split labels in tracks.csv",
            details={"invalid_subsets": invalid_subsets, "invalid_splits": invalid_splits},
        )

    language_code = tracks[("track", "language_code")].map(normalize_text)
    track_tags_count = tracks[("track", "tags")].map(parse_tag_count).astype("int16")

    genre_top = tracks[("track", "genre_top")].map(normalize_text)
    genres_list = tracks[("track", "genres")].map(parse_int_list)
    genres_all_list = tracks[("track", "genres_all")].map(parse_int_list)

    unknown_gids = sorted(
        {gid for gids in genres_all_list for gid in gids if gid not in gid_to_top}
    )
    if unknown_gids:
        raise ArtifactIntegrityError(
            "tracks.csv references genre_ids missing from genres.csv",
            details={"unknown_genre_ids": unknown_gids[:20]},
        )

    top_genre_count = genres_all_list.map(
        lambda xs: len({gid_to_top[g] for g in xs if g in gid_to_top})
    ).astype("int16")
    genre_count = genres_list.map(len).astype("int16")
    genre_all_count = genres_all_list.map(len).astype("int16")
    genre_ids_json = genres_list.map(lambda xs: json.dumps(xs, separators=(",", ":")))

    genre_status: list[str] = []
    genre_group: list[str] = []
    for gt_val, g_all_len in zip(genre_top.tolist(), genre_all_count.tolist(), strict=True):
        if gt_val is not None and pd.notna(gt_val):
            genre_status.append("single_top")
            genre_group.append(str(gt_val))
        elif g_all_len > 0:
            genre_status.append("multi_top")
            genre_group.append("Multi-Genre")
        else:
            genre_status.append("unlabeled")
            genre_group.append("Unlabeled")

    license_raw = tracks[("track", "license")].map(normalize_text)
    license_family = license_raw.map(normalize_license_family)

    year_created = dc_ts.dt.year.astype("int16")
    period_cohort = year_created.map(assign_period_cohort)
    duration_bucket = duration_sec.map(assign_duration_bucket)

    # Deduplication (deterministic: keep lowest track_id because frame is sorted by track_id)
    dup_exact_frame = pd.DataFrame(
        {
            "artist_id": artist_id.to_numpy(),
            "album_id": album_id_raw.to_numpy(),
            "title_norm": title_norm.to_numpy(),
            "duration_sec": duration_sec.to_numpy(),
        }
    )
    is_exact_duplicate = (
        album_id_valid.to_numpy()
        & (title_norm.to_numpy() != "")
        & dup_exact_frame.duplicated(keep="first").to_numpy()
    )

    dup_cross_frame = pd.DataFrame(
        {
            "artist_id": artist_id.to_numpy(),
            "title_norm": title_norm.to_numpy(),
            "duration_sec": duration_sec.to_numpy(),
        }
    )
    is_cross_album_duplicate = (
        (title_norm.to_numpy() != "")
        & dup_cross_frame.duplicated(keep="first").to_numpy()
    )

    flag_zero_duration = (duration_sec <= 0).to_numpy()
    flag_invalid_bitrate = (~bit_rate_valid).to_numpy()
    flag_blank_title = (title_norm == "").to_numpy()
    flag_short_excerpt = ((duration_sec > 0) & (duration_sec < 30)).to_numpy()
    flag_high_bitrate = (bit_rate_valid & (bit_rate_bps > 320_000)).to_numpy()
    flag_long_duration = (duration_sec > 3600).to_numpy()
    flag_future_release_date = (ar_ts.notna() & (ar_ts > _SNAPSHOT_TS)).to_numpy()
    flag_recorded_after_created = (dr_ts.notna() & (dr_ts > dc_ts)).to_numpy()
    flag_pre_1900_recorded = (dr_ts.notna() & (dr_ts < _MIN_VALID_RECORD_DATE)).to_numpy()
    flag_missing_license = license_raw.isna().to_numpy()
    flag_missing_album_id = (~album_id_valid).to_numpy()

    is_excluded = flag_zero_duration | flag_invalid_bitrate | flag_blank_title | is_exact_duplicate
    exclusion_reason = np.full(len(tracks), None, dtype=object)
    # Assign primary reason in strict precedence order (later assignments overwrite? No: reverse)
    exclusion_reason[is_exact_duplicate] = "exact_duplicate"
    exclusion_reason[flag_blank_title] = "blank_title"
    exclusion_reason[flag_invalid_bitrate] = "invalid_bitrate"
    exclusion_reason[flag_zero_duration] = "invalid_duration"

    out = pd.DataFrame(
        {
            "track_id": track_ids,
            "title": title_clean.tolist(),
            "artist_id": artist_id.to_numpy(),
            "artist_name": artist_name.tolist(),
            "artist_location": artist_location.tolist(),
            "album_id": album_id.reset_index(drop=True),
            "album_title": album_title.tolist(),
            "album_type": album_type.tolist(),
            "album_tracks": album_tracks.reset_index(drop=True),
            "album_listens": album_listens.reset_index(drop=True),
            "album_favorites": album_favorites.reset_index(drop=True),
            "album_date_released": [None if pd.isna(x) else x for x in ar_ts.dt.date.tolist()],
            "subset": subset.astype(str).tolist(),
            "split": split.astype(str).tolist(),
            "date_created": dc_ts.dt.date.tolist(),
            "year_created": year_created.to_numpy(),
            "date_recorded": [None if pd.isna(x) else x for x in dr_ts.dt.date.tolist()],
            "release_lag_years": release_lag.astype("float64").to_numpy(),
            "duration_sec": duration_sec.to_numpy(),
            "duration_bucket": duration_bucket.tolist(),
            "bit_rate_kbps": bit_rate_kbps.astype("float64").to_numpy(),
            "listens": listens.to_numpy(),
            "favorites": favorites.to_numpy(),
            "comments": comments.to_numpy(),
            "interest": interest.to_numpy(),
            "track_number": track_number.to_numpy(),
            "language_code": language_code.tolist(),
            "track_tags_count": track_tags_count.to_numpy(),
            "genre_top": [None if pd.isna(x) else str(x) for x in genre_top.tolist()],
            "genre_status": genre_status,
            "genre_group": genre_group,
            "genre_count": genre_count.to_numpy(),
            "genre_all_count": genre_all_count.to_numpy(),
            "top_genre_count": top_genre_count.to_numpy(),
            "genre_ids_json": genre_ids_json.tolist(),
            "license_raw": [None if pd.isna(x) else str(x) for x in license_raw.tolist()],
            "license_family": license_family.tolist(),
            "period_cohort": period_cohort.tolist(),
            "is_exact_duplicate": is_exact_duplicate,
            "is_cross_album_duplicate": is_cross_album_duplicate,
            "flag_zero_duration": flag_zero_duration,
            "flag_invalid_bitrate": flag_invalid_bitrate,
            "flag_blank_title": flag_blank_title,
            "flag_short_excerpt": flag_short_excerpt,
            "flag_high_bitrate": flag_high_bitrate,
            "flag_long_duration": flag_long_duration,
            "flag_future_release_date": flag_future_release_date,
            "flag_recorded_after_created": flag_recorded_after_created,
            "flag_pre_1900_recorded": flag_pre_1900_recorded,
            "flag_missing_license": flag_missing_license,
            "flag_missing_album_id": flag_missing_album_id,
            "is_excluded": is_excluded,
            "exclusion_reason": exclusion_reason,
        }
    )
    return out


def _write_parquet_deterministic(df: pd.DataFrame, dest: Path, *, sort_col: str) -> None:
    """Write single-threaded ZSTD-compressed Parquet via DuckDB with explicit ordering."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".parquet.tmp")
    escaped_tmp = str(tmp).replace("'", "''")
    conn = duckdb.connect(database=":memory:")
    try:
        conn.execute("SET threads = 1;")
        conn.register("frame_src", df)
        conn.execute(
            f"COPY (SELECT * FROM frame_src ORDER BY {sort_col} ASC) "
            f"TO '{escaped_tmp}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 10000);"
        )
    finally:
        conn.close()
    tmp.replace(dest)


def _compute_run_id(source_sha1: str, catalog_sha256: str, genres_sha256: str) -> str:
    payload = f"{DATASET_VERSION}|{SCHEMA_VERSION}|{source_sha1}|{catalog_sha256}|{genres_sha256}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def build_artifacts(settings: Settings | None = None) -> dict[str, Any]:
    """Run complete deterministic offline ETL from cached fma_metadata.zip."""
    from trackflow.analytics import CatalogAnalytics

    cfg = settings or Settings()
    archive_path = cfg.resolved_raw_dir / FMA_ARCHIVE_FILENAME
    archive_info = verify_archive(
        archive_path,
        expected_sha1=FMA_ARCHIVE_SHA1,
        expected_size=FMA_ARCHIVE_SIZE_BYTES,
    )
    member_hashes = verify_zip_member_checksums(archive_path)

    with zipfile.ZipFile(archive_path, "r") as zf:
        with zf.open(FMA_MEMBER_GENRES, "r") as g_stream:
            raw_genres = pd.read_csv(g_stream, index_col=0)
        with zf.open(FMA_MEMBER_TRACKS, "r") as t_stream:
            raw_tracks = pd.read_csv(t_stream, index_col=0, header=[0, 1], low_memory=False)

    genres_df = build_genres_frame(raw_genres)
    catalog_df = build_catalog_frame(raw_tracks, genres_df)

    # Reconciliation assertion: never allow silent drops
    raw_rows = int(len(raw_tracks))
    clean_rows = int((~catalog_df["is_excluded"]).sum())
    excluded_rows = int(catalog_df["is_excluded"].sum())
    if raw_rows != len(catalog_df) or raw_rows != clean_rows + excluded_rows:
        raise ArtifactIntegrityError(
            "Row count reconciliation failed during ETL",
            details={
                "raw_rows": raw_rows,
                "catalog_rows": int(len(catalog_df)),
                "clean_rows": clean_rows,
                "excluded_rows": excluded_rows,
            },
        )

    _write_parquet_deterministic(genres_df, cfg.genres_path, sort_col="genre_id")
    _write_parquet_deterministic(catalog_df, cfg.catalog_path, sort_col="track_id")

    catalog_sha256 = sha256_file(cfg.catalog_path)
    genres_sha256 = sha256_file(cfg.genres_path)
    run_id = _compute_run_id(str(archive_info["sha1"]), catalog_sha256, genres_sha256)

    manifest: dict[str, Any] = {
        "run_id": run_id,
        "schema_version": SCHEMA_VERSION,
        "dataset_version": DATASET_VERSION,
        "snapshot_date": FMA_SNAPSHOT_DATE.isoformat(),
        "source": SOURCE_ATTRIBUTION,
        "source_verification": {
            "archive_filename": FMA_ARCHIVE_FILENAME,
            "archive_size_bytes": archive_info["size_bytes"],
            "archive_sha1": archive_info["sha1"],
            "members_sha1": member_hashes,
        },
        "units": UNITS,
        "row_counts": {
            "raw_rows": raw_rows,
            "catalog_rows": int(len(catalog_df)),
            "clean_rows": clean_rows,
            "excluded_rows": excluded_rows,
            "genre_rows": int(len(genres_df)),
        },
        "default_drift_windows": {
            "reference_from": DEFAULT_REFERENCE_FROM.isoformat(),
            "reference_to": DEFAULT_REFERENCE_TO.isoformat(),
            "compare_from": DEFAULT_COMPARE_FROM.isoformat(),
            "compare_to": DEFAULT_COMPARE_TO.isoformat(),
        },
        "artifacts": {
            "catalog.parquet": {
                "size_bytes": cfg.catalog_path.stat().st_size,
                "sha256": catalog_sha256,
                "row_count": int(len(catalog_df)),
            },
            "genres.parquet": {
                "size_bytes": cfg.genres_path.stat().st_size,
                "sha256": genres_sha256,
                "row_count": int(len(genres_df)),
            },
        },
    }
    cfg.manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    # Build deterministic evidence snapshot using the exact same serving analytics engine
    analytics = CatalogAnalytics(settings=cfg, verify_hashes=True)
    try:
        evidence = {
            "run_id": run_id,
            "schema_version": SCHEMA_VERSION,
            "dataset_version": DATASET_VERSION,
            "quality": analytics.quality_report().model_dump(mode="json"),
            "summary": analytics.summary().model_dump(mode="json"),
            "cohorts": {
                "subset": analytics.cohorts(group_by="subset").model_dump(mode="json"),
                "period_cohort": analytics.cohorts(group_by="period_cohort").model_dump(
                    mode="json"
                ),
                "genre_group": analytics.cohorts(group_by="genre_group").model_dump(mode="json"),
                "license_family": analytics.cohorts(group_by="license_family").model_dump(
                    mode="json"
                ),
                "duration_bucket": analytics.cohorts(group_by="duration_bucket").model_dump(
                    mode="json"
                ),
            },
            "distributions": {
                "duration_sec": analytics.distribution(metric="duration_sec", bins=20).model_dump(
                    mode="json"
                ),
                "bit_rate_kbps": analytics.distribution(metric="bit_rate_kbps", bins=20).model_dump(
                    mode="json"
                ),
                "listens": analytics.distribution(metric="listens", bins=20).model_dump(
                    mode="json"
                ),
                "favorites": analytics.distribution(metric="favorites", bins=20).model_dump(
                    mode="json"
                ),
            },
            "drift": analytics.drift().model_dump(mode="json"),
        }
    finally:
        analytics.close()

    cfg.evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest
