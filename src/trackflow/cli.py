"""Command-line interface for TrackFlow intake, ETL, verification, export, and serving."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import uvicorn

from trackflow.analytics import CatalogAnalytics
from trackflow.config import Settings
from trackflow.errors import TrackFlowError
from trackflow.etl import build_artifacts
from trackflow.ingest import download_fma_metadata


def _cmd_ingest(args: argparse.Namespace) -> int:
    cfg = Settings()
    path = download_fma_metadata(cfg.resolved_raw_dir, force=args.force)
    print(f"Verified cached archive: {path.name} ({path.stat().st_size} bytes)")
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    cfg = Settings()
    if args.ingest:
        download_fma_metadata(cfg.resolved_raw_dir, force=False)
    manifest = build_artifacts(cfg)
    summary = {
        "run_id": manifest["run_id"],
        "row_counts": manifest["row_counts"],
        "artifacts": manifest["artifacts"],
    }
    print(json.dumps(summary, indent=2))
    return 0


def _cmd_verify(_args: argparse.Namespace) -> int:
    cfg = Settings()
    engine = CatalogAnalytics(settings=cfg, verify_hashes=True)
    try:
        health = engine.health(recheck_hashes=True)
        quality = engine.quality_report()
        cohort = engine.cohorts(group_by="subset")
        payload = {
            "health": health.model_dump(mode="json"),
            "reconciliation": quality.reconciliation,
            "subset_total_tracks": cohort.total_tracks,
        }
        print(json.dumps(payload, indent=2))
    finally:
        engine.close()
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    cfg = Settings()
    engine = CatalogAnalytics(settings=cfg, verify_hashes=True)
    try:
        content, _media_type, filename = engine.export_payload(
            args.resource,
            fmt=args.format,
            group_by=args.group_by,
            metric=args.metric,
        )
    finally:
        engine.close()
    if args.output:
        out_path = Path(args.output)
        out_path.write_text(content, encoding="utf-8")
        print(f"Wrote {out_path}")
    else:
        sys.stdout.write(content)
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    uvicorn.run("trackflow.service:app", host=args.host, port=args.port, reload=args.reload)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="trackflow", description="TrackFlow metadata analytics")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="Download and SHA-1-verify FMA metadata archive")
    p_ingest.add_argument("--force", action="store_true", help="Re-download even if cached")
    p_ingest.set_defaults(func=_cmd_ingest)

    p_build = sub.add_parser("build", help="Run deterministic ETL to build compact artifacts")
    p_build.add_argument("--ingest", action="store_true", help="Ensure raw archive is cached first")
    p_build.set_defaults(func=_cmd_build)

    p_verify = sub.add_parser("verify", help="Verify offline artifact checksums and reconciliation")
    p_verify.set_defaults(func=_cmd_verify)

    p_export = sub.add_parser("export", help="Export analytical views as JSON or CSV")
    p_export.add_argument(
        "resource",
        choices=["cohorts", "drift", "distributions", "quality", "summary", "tracks"],
    )
    p_export.add_argument("--format", choices=["json", "csv"], default="json")
    p_export.add_argument("--group-by", default="genre_group")
    p_export.add_argument("--metric", default="duration_sec")
    p_export.add_argument("--output", default=None)
    p_export.set_defaults(func=_cmd_export)

    p_serve = sub.add_parser("serve", help="Run the FastAPI service")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.add_argument("--reload", action="store_true")
    p_serve.set_defaults(func=_cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        code = int(args.func(args))
    except TrackFlowError as exc:
        print(f"ERROR [{exc.code}]: {exc.message}", file=sys.stderr)
        if exc.details:
            print(json.dumps(exc.details, indent=2), file=sys.stderr)
        raise SystemExit(1) from exc
    raise SystemExit(code)


if __name__ == "__main__":
    main()
