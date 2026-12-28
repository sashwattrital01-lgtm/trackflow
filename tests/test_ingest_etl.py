"""Offline unit tests for TrackFlow intake guards, normalization, dedup, and ETL schema."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pandas as pd
import pytest

from trackflow.errors import ArtifactIntegrityError, SourceUnavailableError
from trackflow.etl import (
    build_catalog_frame,
    build_genres_frame,
    normalize_license_family,
)
from trackflow.ingest import safe_extract_members, verify_archive


def _sample_genres() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "#tracks": [10, 5, 8],
            "parent": [0, 1, 0],
            "title": ["Rock", "Punk", "Electronic"],
            "top_level": [1, 1, 3],
        },
        index=pd.Index([1, 2, 3], name="genre_id"),
    )


def _sample_tracks(rows: list[dict[str, object]]) -> pd.DataFrame:
    cols = pd.MultiIndex.from_tuples(
        [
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
        ]
    )
    records = []
    index = []
    for row in rows:
        index.append(row["track_id"])
        records.append(tuple(row[f"{a}.{b}"] for a, b in cols))
    return pd.DataFrame(records, index=pd.Index(index, name="track_id"), columns=cols)


def _base_track(track_id: int, **overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "track_id": track_id,
        "album.favorites": 2,
        "album.id": 100,
        "album.listens": 500,
        "album.title": "Test Album",
        "album.tracks": 5,
        "album.type": "Album",
        "album.date_released": "2010-06-01 00:00:00",
        "artist.id": 10,
        "artist.location": "Austin, TX",
        "artist.name": "Test Artist",
        "set.split": "training",
        "set.subset": "small",
        "track.bit_rate": 320000,
        "track.comments": 0,
        "track.date_created": "2011-06-01 12:00:00",
        "track.date_recorded": "2010-05-01 00:00:00",
        "track.duration": 200,
        "track.favorites": 3,
        "track.genre_top": "Rock",
        "track.genres": "[2]",
        "track.genres_all": "[1, 2]",
        "track.interest": 100,
        "track.language_code": "en",
        "track.license": "Attribution-NonCommercial-ShareAlike 3.0 International",
        "track.listens": 250,
        "track.number": 1,
        "track.tags": "['indie', 'rock']",
        "track.title": f"Song {track_id}",
    }
    row.update(overrides)
    return row


def test_verify_archive_missing_and_corrupt(tmp_path: Path) -> None:
    missing = tmp_path / "fma_metadata.zip"
    with pytest.raises(SourceUnavailableError):
        verify_archive(missing)

    corrupt = tmp_path / "fma_metadata.zip"
    corrupt.write_bytes(b"not-the-right-archive")
    with pytest.raises(ArtifactIntegrityError):
        verify_archive(corrupt, expected_sha1="0" * 40, expected_size=21)
    with pytest.raises(ArtifactIntegrityError):
        verify_archive(corrupt, expected_sha1="0" * 40, expected_size=999)


def test_safe_extract_members_blocks_traversal_and_media(tmp_path: Path) -> None:
    zp = tmp_path / "bad.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("../escape.csv", "a,b\n1,2\n")
        zf.writestr("fma_metadata/song.mp3", b"ID3")
        zf.writestr("fma_metadata/genres.csv", "genre_id,#tracks,parent,title,top_level\n")

    out_dir = tmp_path / "out"
    with pytest.raises(ArtifactIntegrityError):
        safe_extract_members(zp, ["../escape.csv"], out_dir)
    with pytest.raises(ArtifactIntegrityError):
        safe_extract_members(zp, ["fma_metadata/song.mp3"], out_dir)
    with pytest.raises(ArtifactIntegrityError):
        safe_extract_members(zp, ["fma_metadata/missing.csv"], out_dir)

    extracted = safe_extract_members(zp, ["fma_metadata/genres.csv"], out_dir)
    assert extracted["fma_metadata/genres.csv"].exists()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Attribution", "CC BY"),
        ("Creative Commons Attribution", "CC BY"),
        ("Attribution-Share Alike 3.0 United States", "CC BY-SA"),
        ("Attribution NonCommercial 2.5", "CC BY-NC"),
        ("Attribution-Noncommercial-Share Alike 3.0 United States", "CC BY-NC-SA"),
        ("Attribution-NoDerivs 2.0 UK: England & Wales", "CC BY-ND"),
        ("Attribution-Noncommercial-No Derivative Works 3.0 Germany", "CC BY-NC-ND"),
        ("Attribution-NonCommercial-NoDerivs 3.0 France", "CC BY-NC-ND"),
        ("CC0 1.0 Universal", "CC0 / Public Domain"),
        ("Public Domain Mark 1.0", "CC0 / Public Domain"),
        ("Free Music Philosophy", "Other / Unspecified"),
        ("Music Sharing", "Other / Unspecified"),
        (None, "Other / Unspecified"),
        (float("nan"), "Other / Unspecified"),
    ],
)
def test_normalize_license_family(raw: object, expected: str) -> None:
    assert normalize_license_family(raw) == expected  # type: ignore[arg-type]


def test_build_genres_frame_and_hierarchy_validation() -> None:
    gdf = build_genres_frame(_sample_genres())
    assert list(gdf["depth"]) == [0, 1, 0]
    assert gdf.loc[gdf["genre_id"] == 2, "top_level_title"].item() == "Rock"

    bad = _sample_genres().copy()
    bad.loc[2, "parent"] = 999
    with pytest.raises(ArtifactIntegrityError):
        build_genres_frame(bad)


def test_build_catalog_frame_sentinels_dedup_reconciliation_and_determinism() -> None:
    genres_df = build_genres_frame(_sample_genres())
    rows = [
        _base_track(10, **{"track.title": "  My Track  "}),
        # Exact duplicate of track 10 (different whitespace/case, same artist/album/duration)
        _base_track(
            20, **{"track.title": "my   track", "track.date_created": "2014-01-10 00:00:00"}
        ),
        # Cross-album duplicate of track 10 (different album_id -> retained, info-flagged)
        _base_track(30, **{"track.title": "MY TRACK", "album.id": 101}),
        # Zero duration -> excluded
        _base_track(40, **{"track.duration": 0}),
        # Invalid bitrate sentinel -> excluded & bit_rate_kbps is null
        _base_track(50, **{"track.bit_rate": -1, "album.id": -1, "album.tracks": -1}),
        # Blank title -> excluded
        _base_track(60, **{"track.title": "   "}),
        # Multi-genre (genre_top is null, 2 roots in genres_all) -> never imputed
        _base_track(
            70,
            **{
                "track.genre_top": None,
                "track.genres": "[2, 3]",
                "track.genres_all": "[1, 2, 3]",
                "track.duration": 25,  # short excerpt warning, still clean
                "album.date_released": "2018-01-01 00:00:00",  # future release warning
                "track.date_recorded": "2015-01-01 00:00:00",  # after date_created warning
                "track.license": None,
            },
        ),
        # Unlabeled (no genres)
        _base_track(
            80,
            **{
                "track.genre_top": None,
                "track.genres": "[]",
                "track.genres_all": "[]",
                "track.date_created": "2015-02-01 00:00:00",
            },
        ),
    ]

    df_forward = build_catalog_frame(_sample_tracks(rows), genres_df)
    df_reversed = build_catalog_frame(_sample_tracks(list(reversed(rows))), genres_df)
    pd.testing.assert_frame_equal(df_forward, df_reversed)

    by_id = df_forward.set_index("track_id")
    assert by_id.loc[10, "is_excluded"] is False or not bool(by_id.loc[10, "is_excluded"])
    assert bool(by_id.loc[20, "is_exact_duplicate"]) is True
    assert bool(by_id.loc[20, "is_excluded"]) is True
    assert by_id.loc[20, "exclusion_reason"] == "exact_duplicate"

    assert bool(by_id.loc[30, "is_cross_album_duplicate"]) is True
    assert bool(by_id.loc[30, "is_excluded"]) is False

    assert by_id.loc[40, "exclusion_reason"] == "invalid_duration"
    assert by_id.loc[50, "exclusion_reason"] == "invalid_bitrate"
    assert pd.isna(by_id.loc[50, "bit_rate_kbps"])
    assert pd.isna(by_id.loc[50, "album_id"])
    assert pd.isna(by_id.loc[50, "album_tracks"])
    assert by_id.loc[60, "exclusion_reason"] == "blank_title"

    assert pd.isna(by_id.loc[70, "genre_top"])
    assert by_id.loc[70, "genre_status"] == "multi_top"
    assert by_id.loc[70, "genre_group"] == "Multi-Genre"
    assert int(by_id.loc[70, "top_genre_count"]) == 2
    assert bool(by_id.loc[70, "flag_short_excerpt"]) is True
    assert bool(by_id.loc[70, "flag_future_release_date"]) is True
    assert bool(by_id.loc[70, "flag_recorded_after_created"]) is True
    assert bool(by_id.loc[70, "flag_missing_license"]) is True
    assert by_id.loc[70, "license_family"] == "Other / Unspecified"
    assert bool(by_id.loc[70, "is_excluded"]) is False

    assert by_id.loc[80, "genre_status"] == "unlabeled"
    assert by_id.loc[80, "genre_group"] == "Unlabeled"
    assert by_id.loc[80, "period_cohort"] == "comparison"
    assert by_id.loc[10, "period_cohort"] == "reference"

    # Unit conversion: 320000 bps -> 320.0 kbps
    assert float(by_id.loc[10, "bit_rate_kbps"]) == pytest.approx(320.0)
    # Reconciliation
    assert len(df_forward) == 8
    assert int((~df_forward["is_excluded"]).sum()) == 4
    assert int(df_forward["is_excluded"].sum()) == 4
