"""Explicit failure modes for TrackFlow ETL, artifacts, and serving."""

from __future__ import annotations


class TrackFlowError(Exception):
    """Base domain exception with explicit error code."""

    code: str = "trackflow_error"
    status_code: int = 500

    def __init__(self, message: str, *, details: dict[str, object] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class SourceUnavailableError(TrackFlowError):
    """Raised when local raw FMA metadata archive is missing or unreachable."""

    code = "source_unavailable"
    status_code = 503


class ArtifactMissingError(TrackFlowError):
    """Raised when required offline analytical artifacts are not present."""

    code = "artifact_missing"
    status_code = 503


class ArtifactIntegrityError(TrackFlowError):
    """Raised when artifact checksums, schema, or manifest validation fail."""

    code = "artifact_integrity_error"
    status_code = 503


class InvalidFilterError(TrackFlowError):
    """Raised when request query parameters violate analytical invariants."""

    code = "invalid_filter"
    status_code = 422
