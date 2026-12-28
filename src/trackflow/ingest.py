"""Cached, checksum-verified intake of official FMA metadata archive (no media)."""

from __future__ import annotations

import hashlib
import os
import zipfile
from pathlib import Path, PurePosixPath
from typing import BinaryIO

import httpx

from trackflow.config import (
    FMA_ARCHIVE_FILENAME,
    FMA_ARCHIVE_SHA1,
    FMA_ARCHIVE_SIZE_BYTES,
    FMA_GENRES_SHA1,
    FMA_MEMBER_GENRES,
    FMA_MEMBER_TRACKS,
    FMA_METADATA_URL,
    FMA_TRACKS_SHA1,
)
from trackflow.errors import ArtifactIntegrityError, SourceUnavailableError


def sha1_file(path: Path, *, chunk_size: int = 1024 * 1024) -> str:
    """Compute SHA-1 hex digest of a local file."""
    digest = hashlib.sha1()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def sha1_stream(stream: BinaryIO, *, chunk_size: int = 1024 * 1024) -> str:
    """Compute SHA-1 hex digest of a binary stream."""
    digest = hashlib.sha1()
    while chunk := stream.read(chunk_size):
        digest.update(chunk)
    return digest.hexdigest()


def sha256_file(path: Path, *, chunk_size: int = 1024 * 1024) -> str:
    """Compute SHA-256 hex digest of a local file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def verify_archive(
    archive_path: Path,
    *,
    expected_sha1: str = FMA_ARCHIVE_SHA1,
    expected_size: int | None = FMA_ARCHIVE_SIZE_BYTES,
) -> dict[str, object]:
    """Verify cached archive exists, matches expected byte size, and matches SHA-1."""
    if not archive_path.exists():
        raise SourceUnavailableError(
            f"Raw metadata archive not found: {archive_path.name}",
            details={
                "remediation": "Run `trackflow ingest` with network access to populate cache."
            },
        )
    actual_size = archive_path.stat().st_size
    if expected_size is not None and actual_size != expected_size:
        raise ArtifactIntegrityError(
            f"Archive size mismatch for {archive_path.name}: "
            f"expected {expected_size}, got {actual_size}",
            details={"expected_size": expected_size, "actual_size": actual_size},
        )
    actual_sha1 = sha1_file(archive_path)
    if actual_sha1.lower() != expected_sha1.lower():
        raise ArtifactIntegrityError(
            f"Archive SHA-1 mismatch for {archive_path.name}: "
            f"expected {expected_sha1}, got {actual_sha1}",
            details={"expected_sha1": expected_sha1, "actual_sha1": actual_sha1},
        )
    return {"filename": archive_path.name, "size_bytes": actual_size, "sha1": actual_sha1}


def safe_extract_members(
    archive_path: Path,
    members: list[str],
    dest_dir: Path,
) -> dict[str, Path]:
    """Safely extract explicit allowlisted metadata members, blocking path traversal."""
    dest_resolved = dest_dir.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)
    extracted: dict[str, Path] = {}
    with zipfile.ZipFile(archive_path, "r") as zf:
        available = set(zf.namelist())
        for member in members:
            norm = PurePosixPath(member)
            if norm.is_absolute() or ".." in norm.parts:
                raise ArtifactIntegrityError(
                    f"Unsafe zip member path rejected: {member}",
                    details={"member": member},
                )
            if member not in available:
                raise ArtifactIntegrityError(
                    f"Expected member missing from archive: {member}",
                    details={"member": member},
                )
            if norm.suffix.lower() in {".mp3", ".wav", ".flac", ".ogg", ".m4a"}:
                raise ArtifactIntegrityError(
                    f"Audio/media member rejected in metadata-only pipeline: {member}"
                )
            target = (dest_resolved / norm.name).resolve()
            if dest_resolved not in target.parents:
                raise ArtifactIntegrityError(
                    f"Extraction target escaped destination directory: {member}"
                )
            with zf.open(member, "r") as src, target.open("wb") as dst:
                while chunk := src.read(1024 * 1024):
                    dst.write(chunk)
            extracted[member] = target
    return extracted


def verify_zip_member_checksums(archive_path: Path) -> dict[str, str]:
    """Verify inner SHA-1 digests of tracks.csv and genres.csv directly from zip stream."""
    expected = {
        FMA_MEMBER_TRACKS: FMA_TRACKS_SHA1,
        FMA_MEMBER_GENRES: FMA_GENRES_SHA1,
    }
    verified: dict[str, str] = {}
    with zipfile.ZipFile(archive_path, "r") as zf:
        available = set(zf.namelist())
        for member, exp_sha1 in expected.items():
            if member not in available:
                raise ArtifactIntegrityError(
                    f"Required metadata member missing from archive: {member}",
                    details={"member": member},
                )
            with zf.open(member, "r") as stream:
                actual = sha1_stream(stream)
            if actual.lower() != exp_sha1.lower():
                raise ArtifactIntegrityError(
                    f"Member SHA-1 mismatch for {member}: expected {exp_sha1}, got {actual}",
                    details={"member": member, "expected_sha1": exp_sha1, "actual_sha1": actual},
                )
            verified[member] = actual
    return verified


def download_fma_metadata(
    raw_dir: Path,
    *,
    url: str = FMA_METADATA_URL,
    expected_sha1: str = FMA_ARCHIVE_SHA1,
    expected_size: int = FMA_ARCHIVE_SIZE_BYTES,
    force: bool = False,
    timeout_sec: float = 120.0,
) -> Path:
    """Download and cache fma_metadata.zip atomically, verifying size and SHA-1."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    dest = raw_dir / FMA_ARCHIVE_FILENAME
    if dest.exists() and not force:
        verify_archive(dest, expected_sha1=expected_sha1, expected_size=expected_size)
        verify_zip_member_checksums(dest)
        return dest

    tmp_path = raw_dir / f".{FMA_ARCHIVE_FILENAME}.part"
    try:
        with httpx.stream(
            "GET",
            url,
            follow_redirects=True,
            timeout=httpx.Timeout(timeout_sec, connect=30.0),
        ) as response:
            response.raise_for_status()
            digest = hashlib.sha1()
            bytes_written = 0
            with tmp_path.open("wb") as handle:
                for chunk in response.iter_bytes(chunk_size=1024 * 1024):
                    handle.write(chunk)
                    digest.update(chunk)
                    bytes_written += len(chunk)
    except httpx.HTTPError as exc:
        if tmp_path.exists():
            tmp_path.unlink()
        raise SourceUnavailableError(
            f"Failed to download FMA metadata archive from {url}: {exc}",
            details={"url": url},
        ) from exc

    actual_sha1 = digest.hexdigest()
    if bytes_written != expected_size or actual_sha1.lower() != expected_sha1.lower():
        if tmp_path.exists():
            tmp_path.unlink()
        raise ArtifactIntegrityError(
            "Downloaded archive failed integrity check",
            details={
                "expected_size": expected_size,
                "actual_size": bytes_written,
                "expected_sha1": expected_sha1,
                "actual_sha1": actual_sha1,
            },
        )
    os.replace(tmp_path, dest)
    verify_zip_member_checksums(dest)
    return dest
