-- Idempotent data quality and exclusion reconciliation query.

SELECT
    COUNT(*) AS raw_rows,
    SUM(CASE WHEN NOT is_excluded THEN 1 ELSE 0 END) AS clean_rows,
    SUM(CASE WHEN is_excluded THEN 1 ELSE 0 END) AS excluded_rows,
    SUM(CASE WHEN flag_zero_duration THEN 1 ELSE 0 END) AS flag_zero_duration,
    SUM(CASE WHEN flag_invalid_bitrate THEN 1 ELSE 0 END) AS flag_invalid_bitrate,
    SUM(CASE WHEN flag_blank_title THEN 1 ELSE 0 END) AS flag_blank_title,
    SUM(CASE WHEN is_exact_duplicate THEN 1 ELSE 0 END) AS is_exact_duplicate,
    SUM(CASE WHEN is_cross_album_duplicate THEN 1 ELSE 0 END) AS is_cross_album_duplicate,
    SUM(CASE WHEN flag_short_excerpt THEN 1 ELSE 0 END) AS flag_short_excerpt,
    SUM(CASE WHEN flag_high_bitrate THEN 1 ELSE 0 END) AS flag_high_bitrate,
    SUM(CASE WHEN flag_long_duration THEN 1 ELSE 0 END) AS flag_long_duration,
    SUM(CASE WHEN flag_future_release_date THEN 1 ELSE 0 END) AS flag_future_release_date,
    SUM(CASE WHEN flag_recorded_after_created THEN 1 ELSE 0 END) AS flag_recorded_after_created,
    SUM(CASE WHEN flag_pre_1900_recorded THEN 1 ELSE 0 END) AS flag_pre_1900_recorded,
    SUM(CASE WHEN flag_missing_license THEN 1 ELSE 0 END) AS flag_missing_license,
    SUM(CASE WHEN flag_missing_album_id THEN 1 ELSE 0 END) AS flag_missing_album_id
FROM catalog_all
