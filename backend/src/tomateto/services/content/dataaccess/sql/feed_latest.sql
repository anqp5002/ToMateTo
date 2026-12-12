WITH page AS MATERIALIZED (
    SELECT p.id, p.user_id, p.dish_id, p.caption, p.created_at, p.updated_at
    FROM posts p
    WHERE NOT p.is_hidden
      AND (CAST(:author_id AS BIGINT) IS NULL OR p.user_id = CAST(:author_id AS BIGINT))
      AND NOT (p.user_id = ANY(CAST(:blocked_user_ids AS BIGINT[])))
      AND (CAST(:after_time AS TIMESTAMPTZ) IS NULL OR (p.created_at, p.id) < (CAST(:after_time AS TIMESTAMPTZ), CAST(:after_id AS BIGINT)))
    ORDER BY p.created_at DESC, p.id DESC
    LIMIT (CAST(:first AS INTEGER) + 1)
), images AS (
    SELECT pi.post_id,
           jsonb_agg(jsonb_build_object('imageId', pi.id, 'url', ma.url,
                     'position', pi.position) ORDER BY pi.position, pi.id) AS images
    FROM post_images pi JOIN page p ON p.id = pi.post_id
    JOIN media_assets ma ON ma.id = pi.media_id
    GROUP BY pi.post_id
)
SELECT p.id, p.user_id, p.dish_id, d.name AS dish_name, p.caption, p.created_at, p.updated_at,
       0 AS like_count,
       CAST(NULL AS BOOLEAN) AS is_liked,
       CAST(NULL AS BOOLEAN) AS is_saved,
       coalesce(i.images, '[]'::jsonb) AS images
FROM page p JOIN dishes d ON d.id = p.dish_id
LEFT JOIN images i ON i.post_id = p.id
ORDER BY p.created_at DESC, p.id DESC;
