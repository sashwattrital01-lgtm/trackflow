"""Configuration, constants, and provenance metadata for TrackFlow."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Final

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PACKAGE_DIR: Final[Path] = Path(__file__).resolve().parent
SQL_DIR: Final[Path] = PACKAGE_DIR / "sql"

# Official FMA rc1 metadata archive provenance (https://github.com/mdeff/fma)
FMA_METADATA_URL: Final[str] = "https://os.unil.cloud.switch.ch/fma/fma_metadata.zip"
FMA_ARCHIVE_FILENAME: Final[str] = "fma_metadata.zip"
FMA_ARCHIVE_SIZE_BYTES: Final[int] = 358_412_441
FMA_ARCHIVE_SHA1: Final[str] = "f0df49ffe5f2a6008d7dc83c6915b31835dfe733"
FMA_MEMBER_TRACKS: Final[str] = "fma_metadata/tracks.csv"
FMA_MEMBER_GENRES: Final[str] = "fma_metadata/genres.csv"
FMA_MEMBER_CHECKSUMS: Final[str] = "fma_metadata/checksums"
FMA_TRACKS_SHA1: Final[str] = "e65cfe18cbba4e37921b58ea5293c2510329de75"
FMA_GENRES_SHA1: Final[str] = "d2f3a75be03441d324ef9815d23bad33d149c831"
FMA_SNAPSHOT_DATE: Final[date] = date(2017, 5, 9)

SOURCE_ATTRIBUTION: Final[dict[str, str]] = {
    "name": "Free Music Archive (FMA) Metadata — rc1 (2017-05-09)",
    "repository": "https://github.com/mdeff/fma",
    "archive_url": FMA_METADATA_URL,
    "archive_sha1": FMA_ARCHIVE_SHA1,
    "license": "CC BY 4.0",
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "code_license": "MIT (mdeff/fma repository)",
    "media_included": "false (metadata only; no audio files or media links)",
    "citation_text": (
        "Defferrard, M., Benzi, K., Vandergheynst, P., & Bresson, X. (2017). "
        "FMA: A Dataset For Music Analysis. 18th International Society for Music "
        "Information Retrieval Conference (ISMIR), arXiv:1612.01840."
    ),
    "citation_url": "https://arxiv.org/abs/1612.01840",
}

UNITS: Final[dict[str, str]] = {
    "duration_sec": "seconds (s)",
    "bit_rate_kbps": "kilobits per second (kbps, converted from FMA raw bps / 1000)",
    "listens": "cumulative play count as of 2017-05-09 snapshot",
    "favorites": "cumulative favorite count as of 2017-05-09 snapshot",
    "comments": "cumulative comment count as of 2017-05-09 snapshot",
    "interest": "cumulative FMA interest score as of 2017-05-09 snapshot",
    "track_tags_count": "count of tags attached to the track",
    "release_lag_years": "years between album.date_released and track.date_created (days / 365.25)",
    "delta_pp": "percentage points (compare_share - reference_share) * 100",
}

# Balanced full-year default drift windows (excludes partial edge years 2008 and 2017)
DEFAULT_REFERENCE_FROM: Final[date] = date(2009, 1, 1)
DEFAULT_REFERENCE_TO: Final[date] = date(2012, 12, 31)
DEFAULT_COMPARE_FROM: Final[date] = date(2013, 1, 1)
DEFAULT_COMPARE_TO: Final[date] = date(2016, 12, 31)

# Standard industry drift thresholds for PSI
PSI_MODERATE_THRESHOLD: Final[float] = 0.10
PSI_HIGH_THRESHOLD: Final[float] = 0.25

KNOWN_LIMITATIONS: Final[list[str]] = [
    (
        "Age-exposure bias in engagement counts: listens, favorites, comments, and interest are "
        "cumulative snapshot totals captured on 2017-05-09; earlier tracks had longer exposure "
        "windows to accumulate plays and favorites."
    ),
    (
        "Partial boundary years: 2008 starts on 2008-11-25 and 2017 ends on 2017-03-30, so the "
        "default drift windows compare complete calendar years 2009-2012 vs 2013-2016."
    ),
    (
        "Multi-genre genre_top sparsity: FMA leaves track.genre_top null whenever a track maps "
        "to two or more top-level genres (51.4% of raw rows) or has no genres (2.1%). TrackFlow "
        "never imputes a single genre; genre_group labels these explicitly as 'Multi-Genre' or "
        "'Unlabeled'."
    ),
    (
        "Metadata-only catalog: FMA audio files, Echonest/Spotify-derived features, artist bios, "
        "and external URLs are excluded to keep provenance strictly CC BY 4.0 and media-free."
    ),
    (
        "Known FMA rc1 errata: upstream reports short excerpts/length discrepancies (issue #8) "
        "and exact audio duplicates (issue #23). Without audio bytes, deduplication uses "
        "metadata keys (artist_id, album_id, normalized title, duration_sec) for exact "
        "within-album duplicates and flags cross-album duplicates separately."
    ),
    (
        "Static historical snapshot: FMA rc1 does not reflect post-2017 uploads, removals, or "
        "license changes, and artist-chosen per-track audio licenses vary independently of the "
        "CC BY 4.0 metadata license."
    ),
]


def default_repo_root() -> Path:
    """Resolve repository root relative to installed package layout."""
    # src/trackflow/config.py -> repo root is 2 levels up from package dir.
    candidate = PACKAGE_DIR.parent.parent
    if (candidate / "pyproject.toml").exists():
        return candidate
    return Path.cwd()


class Settings(BaseSettings):
    """Runtime settings controllable via TRACKFLOW_* environment variables."""

    model_config = SettingsConfigDict(env_prefix="TRACKFLOW_", extra="ignore")

    data_dir: Path = Field(default_factory=lambda: default_repo_root() / "data")
    raw_dir: Path | None = None
    verify_hashes_on_startup: bool = True
    max_export_rows: int = Field(default=5000, ge=1, le=50_000)

    @property
    def resolved_raw_dir(self) -> Path:
        return self.raw_dir if self.raw_dir is not None else self.data_dir / "raw"

    @property
    def catalog_path(self) -> Path:
        return self.data_dir / "catalog.parquet"

    @property
    def genres_path(self) -> Path:
        return self.data_dir / "genres.parquet"

    @property
    def manifest_path(self) -> Path:
        return self.data_dir / "manifest.json"

    @property
    def evidence_path(self) -> Path:
        return self.data_dir / "evidence.json"
