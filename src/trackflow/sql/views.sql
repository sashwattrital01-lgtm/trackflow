-- Idempotent DuckDB views over TrackFlow compact Parquet artifacts.
-- Placeholders {catalog_path} and {genres_path} are SQL-escaped string literals.

CREATE OR REPLACE VIEW catalog_all AS
SELECT *
FROM read_parquet('{catalog_path}');

CREATE OR REPLACE VIEW catalog_clean AS
SELECT *
FROM catalog_all
WHERE NOT is_excluded;

CREATE OR REPLACE VIEW genres AS
SELECT *
FROM read_parquet('{genres_path}');
