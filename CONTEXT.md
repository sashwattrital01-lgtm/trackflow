# TrackFlow

Auditable music catalog metadata analytics powered by the **Free Music Archive (FMA) `rc1` (2017-05-09)** metadata release under **CC BY 4.0**. Strictly metadata only — no audio files, no media links, no Echonest/Spotify-derived features, no HTML artist bios, and zero network fetches during serving or clean-clone tests.

## Source, License, and Reuse Conditions

- **Source:** Free Music Archive (FMA) metadata archive `fma_metadata.zip` (`rc1`, snapshot `2017-05-09`), official mirror `https://os.unil.cloud.switch.ch/fma/fma_metadata.zip` from `https://github.com/mdeff/fma`.
- **Integrity (verified at intake):**
  - Archive size: `358,412,441` bytes
  - Archive SHA-1: `f0df49ffe5f2a6008d7dc83c6915b31835dfe733`
  - Inner `fma_metadata/tracks.csv` SHA-1: `e65cfe18cbba4e37921b58ea5293c2510329de75`
  - Inner `fma_metadata/genres.csv` SHA-1: `d2f3a75be03441d324ef9815d23bad33d149c831`
- **Metadata license:** **Creative Commons Attribution 4.0 International (CC BY 4.0)** (`https://creativecommons.org/licenses/by/4.0/`). Code in `mdeff/fma` is MIT-licensed.
- **Required citation:**
  > Defferrard, M., Benzi, K., Vandergheynst, P., & Bresson, X. (2017). *FMA: A Dataset For Music Analysis.* 18th International Society for Music Information Retrieval Conference (ISMIR), `arXiv:1612.01840`.
- **Per-track licenses:** Artist-chosen audio licenses recorded in `track.license` (113 raw strings normalized into 8 canonical `license_family` buckets) are independent of the CC BY 4.0 metadata license. Audio is never downloaded or redistributed.
- **Exclusions from raw archive:** Only `tracks.csv` and `genres.csv` are read directly from the zip stream. `features.csv`, `echonest.csv`/`raw_echonest.csv` (Spotify/EchoNest provenance ambiguity), `artist.bio`, `artist.website`, `artist.wikipedia_page`, `album.information`, `track.information`, and raw downloads (`data/raw/`) are excluded from Git and artifacts.

## Run Identity and Compact Offline Artifacts

- **Deterministic `run_id`:** `baf773d1629dc02a`
- **Schema version:** `1.0.0` | **Dataset version:** `fma-rc1-2017-05-09`
- **Determinism verified:** Two consecutive `trackflow build` runs produced identical SHA-256 checksums across all four committed artifacts (no timestamps or local paths inside artifacts).

| Artifact | Size | SHA-256 | Rows |
| --- | ---: | --- | ---: |
| `data/catalog.parquet` | 4,040,162 bytes (3.85 MiB) | `46ef8b4655c1bc52c0017a010239a1bf034d8d46c9399b98d452883f432eb20f` | 106,574 |
| `data/genres.parquet` | 3,976 bytes | `b818d01465571cca84106b4fb87582aaa7c4634d01072c7c6372ff7a78244640` | 163 |
| `data/manifest.json` | 2,617 bytes | `835a9b52c574fc3acb4ce74d590b3002d22ef7c39eb0c3442e8f79a70ad4c397` | — |
| `data/evidence.json` | 90,868 bytes | `08fbdcaf3d459c6c23b03f0717a01f9b267197813dade2c65809f6be66442bd2` | — |

## Cohort, Units, and Quality Reconciliation

- **Raw rows (`tracks.csv`):** `106,574` (`track_id` strictly unique; `0` duplicate IDs)
- **Clean analytical cohort (`NOT is_excluded`):** `106,302` (`16,332` unique artists, `14,839` unique valid albums, `16` top-level genres, `8,212.08` total hours)
- **Excluded rows (`is_excluded`):** `272` (`106,574 == 106,302 + 272`, `reconciles: true`)
  - Primary exclusion reason (precedence: `invalid_duration` > `invalid_bitrate` > `blank_title` > `exact_duplicate`):
    - `exact_duplicate`: `162` (extra rows sharing `(artist_id, album_id, normalized title, duration_sec)` with `album_id > 0`; earliest `track_id` retained)
    - `invalid_bitrate`: `93` primary (`105` total flag hits where raw `bit_rate == -1`)
    - `invalid_duration`: `16` (`duration_sec <= 0`)
    - `blank_title`: `1` (null/whitespace-only title)
- **Informational & warning flags (retained in clean cohort, audited in `/v1/quality`):**
  - `is_cross_album_duplicate`: `1,921` (same `(artist_id, normalized title, duration_sec)` across different albums)
  - `flag_short_excerpt`: `2,041` (`0 < duration_sec < 30s`, all in `large`)
  - `flag_missing_album_id`: `1,025` (raw `album.id == -1`, normalized to `NULL`)
  - `flag_high_bitrate`: `511` (`bit_rate_kbps > 320`, max `448.0 kbps`)
  - `flag_recorded_after_created`: `307` (`date_recorded > date_created`)
  - `flag_long_duration`: `139` (`duration_sec > 3600s`)
  - `flag_missing_license`: `87` (`license_raw IS NULL`, mapped to `Other / Unspecified`)
  - `flag_future_release_date`: `48` (`album.date_released > 2017-05-09`)
  - `flag_pre_1900_recorded`: `5` (`date_recorded < 1900-01-01`)
- **Verified units & sentinel fixes:**
  - `duration_sec`: seconds (`int32`; p50 = `217.0 s`, p25 = `150.0 s`, p75 = `306.0 s`, mean = `278.11 s`, max = `18,350 s`).
  - `bit_rate_kbps`: raw FMA `track.bit_rate` (bits/sec) divided by `1000.0` (`float64`; mode `320.0 kbps`, p50 = `305.62 kbps`, IQR = `128.0 kbps`, min clean = `0.192 kbps`, max = `448.0 kbps`; `-1` sentinel -> `NULL`).
  - `album_id`, `album_tracks`, `album_listens`, `album_favorites`: FMA `-1` missing sentinels (`1,025` for `album_id`, `3,529` for the three album stats) converted to `NULL`.
  - `listens`, `favorites`, `comments`, `interest`: cumulative counts as of `2017-05-09` (`total_listens = 247,631,374`, `listens_p50 = 764.0`, `listens_p90 = 4,867.0`, `total_favorites = 338,199`, `favorites_p50 = 1.0`).
  - `release_lag_years`: `(date_created - album_date_released).days / 365.25` when `album_date_released` is in `[1900-01-01, 2017-05-09]`.
- **Genre taxonomy audit (`genres.csv`):** `163` genres, `16` root genres, max depth `4`, zero missing parents, zero unknown `genre_id` references in `tracks.csv`. On raw rows: `49,598` single-top (`genre_top` populated), `54,745` multi-top (`2`–`8` root genres, `genre_top` intentionally `NULL`, grouped as `Multi-Genre`), and `2,231` unlabeled (`Unlabeled`).

## Key Analytical Results (Verified)

### Clean catalog breakdown

- **Subsets:** `small` `8,000` (`7.53%`, p50 `215s`, `263.07 kbps`, `2,492.5` listens, `100%` single-top), `medium` `16,995` (`15.99%`, p50 `213s`, `256.0 kbps`, `788.0` listens, `100%` single-top), `large` `81,307` (`76.49%`, p50 `218s`, `320.0 kbps`, `629.0` listens, `30.07%` single-top).
- **Period cohorts (`date_created`):** `early_launch` (2008) `2,863` (`2.69%`), `reference` (2009–2012) `48,011` (`45.16%`), `comparison` (2013–2016) `51,178` (`48.14%`), `partial_2017` (2017) `4,250` (`4.00%`).
- **License families:** `CC BY-NC-SA` `43,378` (`40.81%`), `CC BY-NC-ND` `41,827` (`39.35%`), `CC BY-NC` `8,308` (`7.82%`), `CC BY` `6,896` (`6.49%`), `CC BY-SA` `2,778` (`2.61%`), `CC0 / Public Domain` `1,818` (`1.71%`), `CC BY-ND` `962` (`0.91%`), `Other / Unspecified` `335` (`0.32%`).
- **Duration buckets:** `<60s` `4,977` (`4.68%`), `60-179s` `32,808` (`30.86%`), `180-299s` `40,561` (`38.16%`), `300-599s` `21,894` (`20.60%`), `600s+` `6,062` (`5.70%`).
- **Top `genre_group` slices:** `Multi-Genre` `54,627` (`51.39%`), `Rock` `14,172` (`13.33%`), `Experimental` `10,590` (`9.96%`), `Electronic` `9,279` (`8.73%`), `Hip-Hop` `3,552` (`3.34%`), `Folk` `2,796` (`2.63%`), `Pop` `2,323` (`2.19%`), `Unlabeled` `2,228` (`2.10%`).
- **Example slice comparison (`Rock` vs `Electronic`):** Electronic tracks have longer median duration (`240.0 s` vs `189.0 s`, delta `+51.0 s`, `+26.98%`, KS `0.20853`, Cohen's d `0.19835`) and higher median bitrate (`320.0 kbps` vs `256.0 kbps`, delta `+64.0 kbps`, KS `0.29503`, Cohen's d `0.36093`).

### Period drift relative to reference (`2009-01-01..2012-12-31` vs `2013-01-01..2016-12-31`)

Reference `n = 48,011`, Comparison `n = 51,178`. PSI thresholds: `< 0.10` `stable`, `0.10..0.249` `moderate`, `>= 0.25` `high`.

| Feature | Type / Transform | Ref Median | Cmp Median | PSI | JS Div | KS / TVD | Severity |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| `bit_rate_kbps` | numeric (raw) | 256.0 | 320.0 | 0.25435 | 0.04497 | KS 0.23397 | `high` |
| `listens` | numeric (log1p) | 563.0 | 1,140.5 | 0.21197 | 0.03770 | KS 0.20500 | `moderate` |
| `interest` | numeric (log1p) | 1,209.0 | 1,578.0 | 0.04792 | 0.00861 | KS 0.09347 | `stable` |
| `track_tags_count` | numeric (log1p) | 0.0 | 0.0 | 0.02676 | 0.00480 | KS 0.08121 | `stable` |
| `duration_sec` | numeric (raw) | 213.0 | 221.0 | 0.00574 | 0.00103 | KS 0.03464 | `stable` |
| `favorites` | numeric (log1p) | 1.0 | 1.0 | 0.00513 | 0.00093 | KS 0.02643 | `stable` |
| `comments` | numeric (log1p) | 0.0 | 0.0 | 0.00000 | 0.00000 | KS 0.00927 | `stable` |
| `license_family` | categorical | — | — | 0.15471 | 0.02421 | TVD 0.12983 | `moderate` |
| `album_type` | categorical | — | — | 0.12624 | 0.02169 | TVD 0.09778 | `moderate` |
| `genre_group` | categorical | — | — | 0.10882 | 0.01896 | TVD 0.12888 | `moderate` |
| `genre_status` | categorical | — | — | 0.05017 | 0.00903 | TVD 0.11077 | `stable` |
| `subset` | categorical | — | — | 0.01270 | 0.00228 | TVD 0.03091 | `stable` |

Key shifts (comparison minus reference): `Multi-Genre` `+11.08 pp` (single-top-genre share fell from `51.05%` to `40.07%`, reaching `34.20%` in 2016), `Rock` `-5.18 pp`, `CC BY-NC-ND` `-9.69 pp`, `CC BY-NC` `+6.12 pp`, `CC BY` `+4.48 pp`, `Album` `+6.78 pp`, `Radio Program` `-6.18 pp`, `Live Performance` `-3.37 pp`.

## File Paths, API Contract, and Commands

- **Entrypoint:** `trackflow.service:app` (FastAPI) and `trackflow` CLI (`ingest`, `build`, `verify`, `export`, `serve`).
- **Source modules:** `src/trackflow/{config,errors,models,stats,ingest,etl,analytics,service,cli}.py` and SQL templates `src/trackflow/sql/{views,cohort_summary,quality_audit,yearly_growth}.sql`.
- **Tests:** `tests/{test_ingest_etl,test_stats,test_analytics,test_api}.py` (offline, no network).
- **Commands (Python 3.11 `uv` lock):**
  - `uv run pytest -v`
  - `uv run ruff check src tests`
  - `uv run trackflow verify`
  - `uv run trackflow ingest` (online cache build only; not needed on clean clones)
  - `uv run trackflow build` (rebuilds deterministic `data/` artifacts from cached `data/raw/fma_metadata.zip`)
  - `uv run uvicorn trackflow.service:app --host 127.0.0.1 --port 8000`
- **API routes:** `GET /health`, `/v1/meta`, `/v1/quality`, `/v1/summary`, `/v1/cohorts`, `/v1/distributions`, `/v1/compare`, `/v1/drift`, `/v1/tracks`, `/v1/export/{resource}`. Full fields and exact sample requests/responses are documented in [ARCHITECTURE.md](./ARCHITECTURE.md).

## Limitations

- **Age-exposure bias:** `listens`, `favorites`, `comments`, and `interest` are cumulative totals as of `2017-05-09`; older uploads had longer exposure windows (notably, `2013–2016` still exceeded `2009–2012` in median listens, reflecting catalog/traffic shifts as well as exposure).
- **Partial edge years:** `2008` begins `2008-11-25` and `2017` ends `2017-03-30`; default drift compares complete years `2009–2012` vs `2013–2016`.
- **Degenerate quantile-bin PSI on zero-inflated features:** `comments` is `0` for `>97%` of tracks, so reference quantile edges collapse to a single bin (`PSI = 0.00000`); inspect `ks_statistic` (`0.00927`) and `wasserstein_1` (`0.0088`) alongside PSI.
- **Multi-genre `genre_top` sparsity:** `51.4%` of raw rows map to 2–8 root genres and `2.1%` are unlabeled; `genre_top` stays `NULL` rather than imputing a single genre.
- **Low-bitrate upstream outliers:** Clean cohort retains a handful of positive sub-kbps metadata entries (min `0.192 kbps`, likely upstream unit/header quirks) and `511` entries above `320 kbps` (max `448 kbps`, flagged via `flag_high_bitrate`).
- **Known FMA `rc1` errata:** Short excerpts/duration discrepancies (upstream issue #8) and audio-level duplicates (issue #23) cannot be audited from audio bytes in a metadata-only catalog; deduplication uses metadata keys.
- **Historical static snapshot:** No post-2017 uploads, removals, or license changes.

## Ownership and Handoff

Branch `feat/analytics` owns the verified analytical backend, offline CC BY 4.0 data artifacts, SQL cohorts, drift engine, typed FastAPI contract, offline test suite, and docs. The lead independently verifies results and owns the web UI, screenshots, CI, deployment, release, and parent Agent Bridge files.

## Product handoff · December 2026

The lead integrated the interactive client in web/ after independent checks of the analytical branch. Browser tests exercise the built client on desktop and phone against FastAPI. Use README.md for Docker, exports and startup. This supersedes preliminary notes assigning the interface to a future owner.
