/*
  usp_top_products_by_category
  Difficulty 5: window functions / ranking.
  Best-selling products per category (top 3 by RANK, ties included).
*/
CREATE OR ALTER PROCEDURE dbo.usp_top_products_by_category
AS
BEGIN
    SET NOCOUNT ON;

    TRUNCATE TABLE rpt.top_products_by_category;

    WITH product_sales AS (
        SELECT
            p.category,
            p.product_id,
            p.product_name,
            SUM(ol.quantity)                 AS units_sold,
            SUM(ol.quantity * ol.unit_price) AS revenue
        FROM dbo.order_lines AS ol
        INNER JOIN dbo.orders AS o
            ON o.order_id = ol.order_id
        INNER JOIN dbo.products AS p
            ON p.product_id = ol.product_id
        WHERE o.status <> 'cancelled'
        GROUP BY p.category, p.product_id, p.product_name
    ),
    ranked AS (
        SELECT
            category,
            product_id,
            product_name,
            units_sold,
            revenue,
            RANK()       OVER (PARTITION BY category ORDER BY units_sold DESC) AS sales_rank,
            DENSE_RANK() OVER (PARTITION BY category ORDER BY units_sold DESC) AS sales_dense_rank,
            ROW_NUMBER() OVER (PARTITION BY category ORDER BY units_sold DESC, product_id)
                                                                               AS row_num
        FROM product_sales
    )
    INSERT INTO rpt.top_products_by_category
        (category, product_id, product_name, units_sold, revenue,
         sales_rank, sales_dense_rank, row_num)
    SELECT category, product_id, product_name, units_sold, revenue,
           sales_rank, sales_dense_rank, row_num
    FROM ranked
    WHERE sales_rank <= 3;
END
