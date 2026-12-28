-- Idempotent yearly catalog growth and coverage trend query.
-- {where_clause} uses parameterized DuckDB placeholders (?).

SELECT
    year_created,
    COUNT(*) AS track_count,
    COUNT(DISTINCT artist_id) AS unique_artists,
    COUNT(DISTINCT album_id) AS unique_albums,
    ROUND(QUANTILE_CONT(duration_sec, 0.50), 2) AS duration_p50_sec,
    ROUND(QUANTILE_CONT(bit_rate_kbps, 0.50), 2) AS bitrate_p50_kbps,
    ROUND(QUANTILE_CONT(listens, 0.50), 2) AS listens_p50,
    ROUND(AVG(listens), 2) AS listens_mean,
    ROUND(SUM(CASE WHEN genre_top IS NOT NULL THEN 1 ELSE 0 END) * 100.0 / NULLIF(COUNT(*), 0), 2) AS single_top_genre_pct,
    ROUND(SUM(CASE WHEN genre_status = 'multi_top' THEN 1 ELSE 0 END) * 100.0 / NULLIF(COUNT(*), 0), 2) AS multi_genre_pct,
    ROUND(SUM(CASE WHEN genre_status = 'unlabeled' THEN 1 ELSE 0 END) * 100.0 / NULLIF(COUNT(*), 0), 2) AS unlabeled_genre_pct,
    ROUND(SUM(CASE WHEN license_family IN ('CC BY', 'CC BY-SA', 'CC0 / Public Domain') THEN 1 ELSE 0 END) * 100.0 / NULLIF(COUNT(*), 0), 2) AS permissive_license_pct
FROM catalog_all
WHERE {where_clause}
GROUP BY year_created
ORDER BY year_created ASC
