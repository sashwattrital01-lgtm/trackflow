# TrackFlow

[![Verify TrackFlow](https://github.com/sashwattrital01-lgtm/trackflow/actions/workflows/ci.yml/badge.svg)](https://github.com/sashwattrital01-lgtm/trackflow/actions/workflows/ci.yml)

**How much of a changing catalog reflects new tracks, and how much reflects the way they were labeled?** TrackFlow helps analysts inspect coverage, compare cohorts and audit exclusions using the Free Music Archive metadata release.

The snapshot contains **106,574 rows**. After **272 exclusions**, 106,302 tracks from 16,332 artists remain. Median duration moved from 213 seconds in 2009–2012 to 221 seconds in 2013–2016. Cumulative listens give older additions more time to accumulate plays. The dashboard keeps those counts separate from the additions timeline.

![TrackFlow desktop dashboard showing the default analysis](docs/desktop.png)

[Phone layout](docs/phone.png) · [Methods and source contract](CONTEXT.md) · [Architecture](ARCHITECTURE.md)

## Run the interactive dashboard

Use Python 3.11, uv and Node.js 24 or newer. Run these commands from a terminal.

```sh
git clone https://github.com/sashwattrital01-lgtm/trackflow.git
cd trackflow
uv sync --frozen --python 3.11
npm ci --ignore-scripts
npm run build
uv run --frozen uvicorn serve:app --host 127.0.0.1 --port 8000
```

Open [the dashboard](http://127.0.0.1:8000) or [the API reference](http://127.0.0.1:8000/docs). The dashboard and API share one origin. This is a local app with a public source repository. No hosted demo is configured.

**Catalog** filters the KPI cards, yearly chart, track length distribution, ranked table and exported genre breakdown. Select a bar to inspect a year, or a genre to drill down. **Cohort drift** compares separate date windows using the entire clean catalog and exports the selected category shares. **Data quality** reconciles the exclusions with the source archive.

For each bin or category with reference share p and comparison share q, its contribution to the population stability index is (q − p) × ln(q / p), with smoothing for empty cells. Interpret large shifts as prompts for review. Changes in tagging policy and exposure time can affect the result.

### Docker

```sh
docker build -t trackflow .
docker run --rm -p 127.0.0.1:8000:8000 trackflow
```

## Data flow

```mermaid
flowchart LR
  F[FMA metadata rc1] --> V[Checksum and validation]
  V --> Q[Parquet catalog and quality flags]
  Q --> D[SQL aggregations and drift]
  D --> A
  A[FastAPI] --> U[React and TypeScript]
  U --> X[CSV and PDF]
```

## Verification

After building the dashboard, run the offline analysis tests and the browser suite. The first Playwright install downloads Chromium.

```sh
uv run --frozen ruff check src tests serve.py
uv run --frozen pytest -v
npx playwright install chromium
npm test
```

GitHub Actions repeats the application checks and launches a separate Docker build to verify the production page, health endpoint and a real result.

## Analytical service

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
