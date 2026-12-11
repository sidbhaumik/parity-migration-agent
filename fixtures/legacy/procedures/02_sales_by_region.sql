/*
  usp_sales_by_region
  Difficulty 2: joins + GROUP BY.
  Revenue by customer region, net of line discounts, excluding cancelled orders.
*/
CREATE OR ALTER PROCEDURE dbo.usp_sales_by_region
AS
BEGIN
    SET NOCOUNT ON;

    TRUNCATE TABLE rpt.sales_by_region;

    INSERT INTO rpt.sales_by_region (region, order_count, customer_count, units_sold, gross_revenue)
    SELECT
        UPPER(LTRIM(RTRIM(c.region)))                       AS region,
        COUNT(DISTINCT o.order_id)                          AS order_count,
        COUNT(DISTINCT c.customer_id)                       AS customer_count,
        SUM(ol.quantity)                                    AS units_sold,
        SUM(ol.quantity * ol.unit_price * (100 - ISNULL(ol.discount_pct, 0)) / 100)
                                                            AS gross_revenue
    FROM dbo.orders AS o
    INNER JOIN dbo.customers AS c
        ON c.customer_id = o.customer_id
    INNER JOIN dbo.order_lines AS ol
        ON ol.order_id = o.order_id
    WHERE o.status <> 'cancelled'
    GROUP BY UPPER(LTRIM(RTRIM(c.region)));
END
