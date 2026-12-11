/*
  usp_order_size_bands
  Difficulty 3: CASE + ISNULL + integer division.
  One row per order with its size band. Orders without lines are kept.
*/
CREATE OR ALTER PROCEDURE dbo.usp_order_size_bands
AS
BEGIN
    SET NOCOUNT ON;

    TRUNCATE TABLE rpt.order_size_bands;

    INSERT INTO rpt.order_size_bands
        (order_id, channel, line_count, total_units, avg_units_per_line, shipping_fee, size_band)
    SELECT
        o.order_id,
        ISNULL(o.channel, 'unknown'),
        COUNT(ol.order_line_id),
        ISNULL(SUM(ol.quantity), 0),
        CASE
            WHEN COUNT(ol.order_line_id) = 0 THEN 0
            ELSE SUM(ol.quantity) / COUNT(ol.order_line_id)
        END,
        ISNULL(o.shipping_fee, 0),
        CASE
            WHEN ISNULL(SUM(ol.quantity), 0) >= 20 THEN 'LARGE'
            WHEN ISNULL(SUM(ol.quantity), 0) >= 5  THEN 'MEDIUM'
            ELSE 'SMALL'
        END
    FROM dbo.orders AS o
    LEFT JOIN dbo.order_lines AS ol
        ON ol.order_id = o.order_id
    GROUP BY o.order_id, o.channel, o.shipping_fee;
END
