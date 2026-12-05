INSERT INTO recipe_rewrite (
    recipe_id, market, locale, variant_type, status
)
SELECT
    recipe_id, ?, ?, variant_type, ?
FROM recipe_rewrite
WHERE id = ?
ON DUPLICATE KEY UPDATE
    status = VALUES(status),
    id = LAST_INSERT_ID(id);
