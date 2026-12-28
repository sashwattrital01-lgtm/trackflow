# TrackFlow Architecture

Offline-reproducible, metadata-only music catalog analytics backend built with Python 3.11 (`uv`), DuckDB, pandas, NumPy, Pydantic v2, and FastAPI.

## Data Flow

```text
Cached local intake (data/raw/fma_metadata.zip, gitignored)
  └─ trackflow.ingest: size + archive SHA-1 + inner tracks.csv/genres.csv SHA-1 verification
       └─ trackflow.etl (read directly from zip stream, zero audio/media extracted)
            ├─ Schema check, -1 sentinel normalization, bps -> kbps conversion
            ├─ Genre hierarchy validation (genres.csv) & multi-genre tagging (never imputed)
            ├─ License normalization (113 raw strings -> 8 canonical families)
            ├─ Deterministic dedup (keep lowest track_id) & explicit exclusion audit
            └─ Single-threaded ZSTD Parquet writes + manifest.json + evidence.json
                 └─ trackflow.analytics (CatalogAnalytics, read-only DuckDB + SHA-256 check)
                      ├─ Idempotent SQL views & parameterized cohort/quality/growth templates
                      ├─ trackflow.stats (pure NumPy distributions, KS, W1, Cohen's d, PSI, JS, TVD)
                      └─ trackflow.service:app (typed FastAPI + JSON/CSV exports)
```

Serving, exports, and all clean-clone tests run exclusively against committed `data/` artifacts and never access the network or `data/raw/`.

## Storage & Artifact Schema

### `data/catalog.parquet` (106,574 rows, sorted by `track_id`, ZSTD)

- **Identity & taxonomy:** `track_id` (`int32`, PK), `title`, `artist_id`, `artist_name`, `artist_location`, `album_id` (`Int32`, `-1 -> NULL`), `album_title`, `album_type`, `album_tracks` (`Int32`), `album_listens` (`Int64`), `album_favorites` (`Int32`), `album_date_released` (`date`), `subset` (`small|medium|large`), `split` (`training|validation|test`), `genre_top` (nullable, never imputed), `genre_status` (`single_top|multi_top|unlabeled`), `genre_group`, `genre_count`, `genre_all_count`, `top_genre_count`, `genre_ids_json`, `license_raw`, `license_family`.
- **Dates, units, & engagement:** `date_created` (`date`, non-null), `year_created` (`int16`), `period_cohort` (`early_launch|reference|comparison|partial_2017`), `date_recorded` (`date`, nullable), `release_lag_years` (`float64`, nullable), `duration_sec` (`int32`, seconds), `duration_bucket` (`invalid|<60s|60-179s|180-299s|300-599s|600s+`), `bit_rate_kbps` (`float64`, `raw_bps / 1000.0`, nullable), `listens` (`int64`), `favorites` (`int32`), `comments` (`int32`), `interest` (`int64`), `track_number` (`int32`), `language_code`, `track_tags_count` (`int16`).
- **Audit & exclusion flags:** `is_exact_duplicate`, `is_cross_album_duplicate`, `flag_zero_duration`, `flag_invalid_bitrate`, `flag_blank_title`, `flag_short_excerpt`, `flag_high_bitrate`, `flag_long_duration`, `flag_future_release_date`, `flag_recorded_after_created`, `flag_pre_1900_recorded`, `flag_missing_license`, `flag_missing_album_id`, `is_excluded` (`bool`), `exclusion_reason` (nullable primary reason).

### `data/genres.parquet` (163 rows, sorted by `genre_id`, ZSTD)

- `genre_id` (`int32`, PK), `title`, `parent_id` (`0` for root), `top_level_id`, `top_level_title`, `depth` (`int16`), `fma_listed_track_count` (`int32`).

### `data/manifest.json` & `data/evidence.json`

- `manifest.json`: deterministic `run_id` (`sha256(dataset|schema|source_sha1|catalog_sha256|genres_sha256)[:16]`), `schema_version`, `dataset_version`, `source` (CC BY 4.0 attribution & citation), `source_verification` (archive + inner CSV SHA-1s), `units`, `row_counts`, `default_drift_windows`, and SHA-256 + byte size of each Parquet artifact. No wall-clock timestamps or local paths.
- `evidence.json`: deterministic snapshot computed directly by `CatalogAnalytics` for `quality`, `summary`, core `cohorts`, core `distributions`, and default `drift`.

## Idempotent SQL Layer (`src/trackflow/sql/`)

- `views.sql`: `CREATE OR REPLACE VIEW catalog_all`, `catalog_clean`, `genres` over Parquet files. Re-running produces identical state.
- `cohort_summary.sql`: parameterized cohort aggregation with `GROUP BY` expression resolved strictly from an allowlist (`COHORT_SPECS`), bound `?` filters, and unit-labeled outputs.
- `quality_audit.sql`: full reconciliation of raw vs clean vs excluded rows and all 13 quality flags.
- `yearly_growth.sql`: yearly catalog volume, medians, genre-coverage shares, and permissive-license share.

All user query values are bound via DuckDB `?` parameters (never string-interpolated). DuckDB queries run single-threaded under a `threading.Lock` for safe FastAPI threadpool access.

## Failure Behavior

| Condition | Domain Error | HTTP / CLI Behavior |
| --- | --- | --- |
| Missing `data/manifest.json` or Parquet artifact | `ArtifactMissingError` | HTTP `503` JSON (`error.code = "artifact_missing"`); CLI exit `1`. Never hits network. |
| Tampered/corrupt artifact size, SHA-256, or JSON | `ArtifactIntegrityError` | HTTP `503` JSON (`error.code = "artifact_integrity_error"`); CLI exit `1`. Checked on startup and on `/health`. |
| Missing local `fma_metadata.zip` during ETL | `SourceUnavailableError` | CLI exit `1` with remediation hint (`trackflow ingest`). Never substitutes synthetic data. |
| Bad zip member path (`..`, absolute, audio ext) | `ArtifactIntegrityError` | Rejected before extraction. |
| Invalid query enum, inverted date/duration/bitrate range, out-of-bounds `bins`/`limit` | `InvalidFilterError` / FastAPI validation | HTTP `422` JSON validation error. |
| Valid filter matching zero rows | — | HTTP `200` with `track_count: 0`, empty `bins`, and `null` stats (no NaN/Inf). |
| CSV formula-like metadata text (`=`, `+`, `-`, `@`, `\t`, `\r`) | — | Prefixed with `'` in CSV exports; numbers remain untouched. |

## API Contract (`trackflow.service:app`)

| Method & Path | Purpose | Key Query Parameters |
| --- | --- | --- |
| `GET /health` | Rechecks artifact SHA-256 checksums and row counts | — |
| `GET /v1/meta` | Provenance, CC BY 4.0 license, units, hashes, filter options, limitations | — |
| `GET /v1/quality` | Reconciliation, primary exclusions, flags, missingness, genre taxonomy audit | — |
| `GET /v1/summary` | KPIs, top genres, licenses, subsets, yearly growth | Shared `TrackFilter` params |
| `GET /v1/cohorts` | Idempotent SQL cohort table | `group_by` + shared `TrackFilter` |
| `GET /v1/distributions` | Histogram bins (linear w/ overflow or `log10_1p`) + exact quantiles | `metric`, `bins` (5–60), `scale`, `clip_percentile` + `TrackFilter` |
| `GET /v1/compare` | Side-by-side slice A vs B deltas, Cohen's d, KS, W1, category shifts | `a_*` and `b_*` filters, `a_label`, `b_label` |
| `GET /v1/drift` | Feature + categorical drift vs reference & yearly drift trajectory | `reference_from/to`, `compare_from/to` + `TrackFilter` |
| `GET /v1/tracks` | Paginated metadata browser (no media/audio URLs) | `sort_by`, `sort_dir`, `limit` (1–200), `offset`, `TrackFilter` |
| `GET /v1/export/{resource}` | Exact API result export (`cohorts|drift|distributions|quality|summary|tracks`) | `format=json|csv`, resource params, `TrackFilter` (`tracks` capped at 5,000 rows) |

Shared `TrackFilter` query parameters: `genre_top`, `genre_group`, `subset` (`small|medium|large`), `split` (`training|validation|test`), `license_family`, `album_type`, `period_cohort`, `date_from`, `date_to`, `min_duration_sec`, `max_duration_sec`, `min_bitrate_kbps`, `max_bitrate_kbps`, `min_listens`, `q` (literal title/artist substring), `include_excluded`, `include_duplicates`.

### Exact Sample API Requests & Responses (`run_id: baf773d1629dc02a`)

```http
GET /health
```
```json
{
  "status": "ok",
  "run_id": "baf773d1629dc02a",
  "schema_version": "1.0.0",
  "dataset_version": "fma-rc1-2017-05-09",
  "raw_rows": 106574,
  "clean_rows": 106302,
  "excluded_rows": 272,
  "hashes_verified": true
}
```

```http
GET /v1/summary?genre_top=Rock&date_from=2013-01-01&date_to=2016-12-31
```
```json
{
  "run_id": "baf773d1629dc02a",
  "filters_applied": { "genre_top": ["Rock"], "date_from": "2013-01-01", "date_to": "2016-12-31" },
  "kpis": {
    "track_count": 5076,
    "unique_artists": 756,
    "unique_albums": 757,
    "duration_p50_sec": 188.0,
    "bitrate_p50_kbps": 256.0,
    "listens_p50": 703.0,
    "single_top_genre_pct": 100.0
  }
}
```

```http
GET /v1/cohorts?group_by=subset
```
Returns `query_id: "cohort_summary_by_subset"`, `sql_file: "src/trackflow/sql/cohort_summary.sql"`, `total_tracks: 106302`, and rows for `small` (`8,000`), `medium` (`16,995`), and `large` (`81,307`).

```http
GET /v1/distributions?metric=duration_sec&bins=10
```
Returns `scale: "linear"`, `overflow_count: 1063` (above p99 `1655.0 s`), `stats.p50: 217.0`, `stats.iqr: 156.0`, and 10 explicit bins (`bin_index: 0` covers `[1.0, 166.4]`, count `32,781`, share `0.308376`).

```http
GET /v1/compare?a_genre_top=Rock&b_genre_top=Electronic&a_label=Rock&b_label=Electronic
```
Returns `duration_sec` median `189.0` vs `240.0` (`+51.0 s`, `+26.98%`, KS `0.20853`, W1 `42.9949`) and `bit_rate_kbps` median `256.0` vs `320.0` (`+64.0 kbps`, KS `0.29503`, W1 `22.2551`).

```http
GET /v1/drift
```
Default window `2009-01-01..2012-12-31` (`48,011` tracks) vs `2013-01-01..2016-12-31` (`51,178` tracks): 7 numeric features (`bit_rate_kbps` `high` PSI `0.25435`, `listens` `moderate` PSI `0.21197`), 5 categorical features (`license_family` `0.15471`, `album_type` `0.12624`, `genre_group` `0.10882`), and 10 yearly trajectory points (`2008..2017`).

```http
GET /v1/tracks?limit=2&sort_by=listens&sort_dir=desc
GET /v1/export/cohorts?group_by=subset&format=csv
```
Top track metadata rows (`track_id: 42377` "Night Owl" by Broke For Free, `543,252` listens; `track_id: 81466` "Starling" by Podington Bear, `491,235` listens) with zero URL/audio fields; CSV export returns 4 lines (header + 3 subset rows) with `Content-Type: text/csv; charset=utf-8`.

## Verification Gates

- `uv run pytest -v` — offline unit, statistical, real-artifact reconciliation, tamper/missing-artifact, API contract, CSV safety, and CLI verification tests (`33 passed`).
- `uv run ruff check src tests` — clean lint across Python 3.11 target (`E`, `F`, `I`, `UP`, `B`, `SIM`).
- `uv run trackflow verify` — verifies SHA-256 checksums, `raw == clean + excluded`, and subset cohort sum.
- Determinism gate: running `uv run trackflow build` twice against cached `data/raw/fma_metadata.zip` produces identical SHA-256 digests for `catalog.parquet`, `genres.parquet`, `manifest.json`, and `evidence.json`.

## Product runtime

The production entry point serve.py mounts the Vite build after the API routes. The client cancels outdated requests, shows failures with a retry action and derives its downloadable tables from the response. Browser tests use a temporary loopback service. The container uses a separate Node build stage and runs the Python application as a non-root user.
