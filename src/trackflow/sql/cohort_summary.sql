-- Idempotent parameterized cohort aggregation query.
-- {cohort_expr} is resolved strictly from an allowlist in analytics.py (never raw user SQL).
-- {where_clause} uses parameterized DuckDB placeholders (?).

WITH filtered AS (
    SELECT *
    FROM catalog_all
    WHERE {where_clause}
),
totals AS (
    SELECT COUNT(*) AS grand_total
    FROM filtered
)
SELECT
    COALESCE(CAST({cohort_expr} AS VARCHAR), 'Unknown') AS cohort,
    COUNT(*) AS track_count,
    ROUND(COUNT(*) * 100.0 / NULLIF(MAX(totals.grand_total), 0), 4) AS share_pct,
    COUNT(DISTINCT artist_id) AS unique_artists,
    COUNT(DISTINCT album_id) AS unique_albums,
    ROUND(SUM(duration_sec) / 3600.0, 2) AS total_duration_hours,
    ROUND(AVG(duration_sec), 2) AS duration_mean_sec,
    ROUND(QUANTILE_CONT(duration_sec, 0.25), 2) AS duration_p25_sec,
    ROUND(QUANTILE_CONT(duration_sec, 0.50), 2) AS duration_p50_sec,
    ROUND(QUANTILE_CONT(duration_sec, 0.75), 2) AS duration_p75_sec,
    ROUND(QUANTILE_CONT(duration_sec, 0.90), 2) AS duration_p90_sec,
    ROUND(AVG(bit_rate_kbps), 2) AS bitrate_mean_kbps,
    ROUND(QUANTILE_CONT(bit_rate_kbps, 0.50), 2) AS bitrate_p50_kbps,
    SUM(listens) AS total_listens,
    ROUND(AVG(listens), 2) AS listens_mean,
    ROUND(QUANTILE_CONT(listens, 0.50), 2) AS listens_p50,
    ROUND(QUANTILE_CONT(listens, 0.90), 2) AS listens_p90,
    SUM(favorites) AS total_favorites,
    ROUND(AVG(favorites), 3) AS favorites_mean,
    ROUND(QUANTILE_CONT(favorites, 0.50), 2) AS favorites_p50,
    ROUND(SUM(CASE WHEN listens = 0 THEN 1 ELSE 0 END) * 100.0 / NULLIF(COUNT(*), 0), 3) AS zero_listen_pct,
    ROUND(SUM(CASE WHEN date_recorded IS NULL THEN 1 ELSE 0 END) * 100.0 / NULLIF(COUNT(*), 0), 3) AS missing_date_recorded_pct,
    ROUND(SUM(CASE WHEN genre_top IS NOT NULL THEN 1 ELSE 0 END) * 100.0 / NULLIF(COUNT(*), 0), 3) AS single_top_genre_pct
FROM filtered
CROSS JOIN totals
GROUP BY 1
ORDER BY {order_by}
