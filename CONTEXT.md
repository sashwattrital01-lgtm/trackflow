# TrackFlow

Build an auditable music catalog with metadata only. Prefer Free Music Archive (FMA) metadata under CC BY 4.0 with citation if Spotify permissions are unclear, or another documented openly licensed real catalog. No media. Validate schema, units, ranges, dates, duplicates and missing values, with idempotent ETL and SQL cohort queries. Compare observed genre, duration and date slices, drift, exclusions and distributions. Include compact licensed data or aggregates for interactive queries on a clean clone.

## Ownership and acceptance

One writer owns the analytics branch. Record sources and their reuse conditions, cohort and units, evaluation, file paths, API fields, run identity, test commands, limitations and handoff below. Verify real source access and terms before use. Keep credentials, raw downloads, agent notes, local paths and user uploads out of Git. Use a Python 3.11 uv lock, deterministic artifacts, offline tests and typed FastAPI. The lead independently checks the analytical results and builds the web interface, screenshots, deployment and release after acceptance.
