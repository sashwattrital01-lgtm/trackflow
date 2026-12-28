# TrackFlow

Auditable, offline-reproducible music catalog metadata analytics built from the **Free Music Archive (FMA) `rc1` (2017-05-09)** metadata release (**CC BY 4.0**). Metadata only — no audio files, no media links, no network calls during serving or tests.

## Quickstart (Clean Clone, Offline)

Requires Python 3.11 and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync --python 3.11
uv run trackflow verify
uv run pytest -v
uv run ruff check src tests
uv run uvicorn trackflow.service:app --host 127.0.0.1 --port 8000
```

## Rebuild From Raw FMA Metadata (Optional)

Raw downloads stay cached under `data/raw/` (gitignored) and are SHA-1-verified against official `mdeff/fma` checksums.

```bash
uv run trackflow ingest
uv run trackflow build
```

## Attribution

Metadata source: Free Music Archive (`mdeff/fma`, `rc1`), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

> Defferrard, M., Benzi, K., Vandergheynst, P., & Bresson, X. (2017). *FMA: A Dataset For Music Analysis.* ISMIR 2017, `arXiv:1612.01840`.

See [CONTEXT.md](./CONTEXT.md) for data quality reconciliation, analytical results, and limitations, and [ARCHITECTURE.md](./ARCHITECTURE.md) for schema, failure modes, and sample API requests.
