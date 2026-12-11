/*
  usp_dynamic_region_report
  Difficulty 8: dynamic SQL. Expected outcome: NEEDS_HUMAN.
  Top customers by revenue, optionally for one region. The statement text is assembled at
  run time (TOP size and an optional filter), so its shape is unknown until execution.
*/
CREATE OR ALTER PROCEDURE dbo.usp_dynamic_region_report
    @region NVARCHAR(20) = NULL,
    @top_n  INT = 5
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @sql NVARCHAR(MAX);

    SET @sql = N'SELECT TOP (' + CAST(@top_n AS NVARCHAR(10)) + N')
        UPPER(LTRIM(RTRIM(c.region))) AS region,
        c.customer_id,
        SUM(ol.quantity * ol.unit_price) AS gross_revenue
    FROM dbo.customers AS c
    INNER JOIN dbo.orders AS o ON o.customer_id = c.customer_id
    INNER JOIN dbo.order_lines AS ol ON ol.order_id = o.order_id
    WHERE o.status <> ''cancelled''';

    IF @region IS NOT NULL
        SET @sql = @sql + N' AND c.region = @r';

    SET @sql = @sql + N'
    GROUP BY UPPER(LTRIM(RTRIM(c.region))), c.customer_id
    ORDER BY gross_revenue DESC, c.customer_id';

    TRUNCATE TABLE rpt.region_report;

    INSERT INTO rpt.region_report (region, customer_id, gross_revenue)
    EXEC sp_executesql @sql, N'@r NVARCHAR(20)', @r = @region;
END
