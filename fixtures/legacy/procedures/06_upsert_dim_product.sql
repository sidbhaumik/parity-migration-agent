/*
  usp_upsert_dim_product
  Difficulty 6: MERGE upsert.
  Syncs the product dimension from the live catalogue. Discontinued products, and products
  that disappeared from the catalogue, are retired (is_current = 0), never deleted.
*/
CREATE OR ALTER PROCEDURE dbo.usp_upsert_dim_product
AS
BEGIN
    SET NOCOUNT ON;

    MERGE rpt.dim_product AS t
    USING (
        SELECT
            p.product_id,
            UPPER(RTRIM(p.sku))                  AS sku,
            p.product_name,
            ISNULL(p.category, 'Uncategorized')  AS category,
            p.unit_price                         AS list_price
        FROM dbo.products AS p
        WHERE p.is_discontinued = 0
    ) AS s
        ON t.product_id = s.product_id
    WHEN MATCHED AND (
            t.sku <> s.sku
         OR t.product_name <> s.product_name
         OR t.category <> s.category
         OR t.list_price <> s.list_price
         OR t.is_current = 0
    ) THEN
        UPDATE SET
            t.sku          = s.sku,
            t.product_name = s.product_name,
            t.category     = s.category,
            t.list_price   = s.list_price,
            t.is_current   = 1,
            t.last_action  = 'UPDATE'
    WHEN NOT MATCHED BY TARGET THEN
        INSERT (product_id, sku, product_name, category, list_price, is_current, last_action)
        VALUES (s.product_id, s.sku, s.product_name, s.category, s.list_price, 1, 'INSERT')
    WHEN NOT MATCHED BY SOURCE THEN
        UPDATE SET
            t.is_current  = 0,
            t.last_action = 'RETIRE';
END
