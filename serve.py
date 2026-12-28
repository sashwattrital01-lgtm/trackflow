"""Serve the production dashboard and the existing API on the same origin."""

from pathlib import Path

from fastapi.staticfiles import StaticFiles

from trackflow.service import app

app.mount("/", StaticFiles(directory=Path(__file__).parent / "dist", html=True), name="web")
