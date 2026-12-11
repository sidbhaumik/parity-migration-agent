/*
  usp_compute_loyalty_points
  Difficulty 7: cursor loop.
  Walks active customers one at a time and computes spend, average order value,
  points and tier. Cancelled orders do not count; pending orders with no lines do.
*/
CREATE OR ALTER PROCEDURE dbo.usp_compute_loyalty_points
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @customer_id INT;
    DECLARE @order_count INT;
    DECLARE @spend DECIMAL(12, 2);
    DECLARE @avg_order DECIMAL(12, 2);
    DECLARE @points INT;
    DECLARE @tier VARCHAR(10);

    TRUNCATE TABLE rpt.loyalty_points;

    DECLARE customer_cursor CURSOR LOCAL FAST_FORWARD FOR
        SELECT customer_id
        FROM dbo.customers
        WHERE is_active = 1
        ORDER BY customer_id;

    OPEN customer_cursor;
    FETCH NEXT FROM customer_cursor INTO @customer_id;

    WHILE @@FETCH_STATUS = 0
    BEGIN
        SELECT @order_count = COUNT(*)
        FROM dbo.orders
        WHERE customer_id = @customer_id
          AND status <> 'cancelled';

        SELECT @spend = SUM(ol.quantity * ol.unit_price)
        FROM dbo.orders AS o
        INNER JOIN dbo.order_lines AS ol
            ON ol.order_id = o.order_id
        WHERE o.customer_id = @customer_id
          AND o.status <> 'cancelled';

        SET @spend = ISNULL(@spend, 0);

        IF @order_count = 0
            SET @avg_order = 0;
        ELSE
            SET @avg_order = ROUND(@spend / @order_count, 2);

        SET @points = FLOOR(@spend / 10);

        SET @tier = CASE
                        WHEN @points >= 100 THEN 'PLATINUM'
                        WHEN @points >= 20  THEN 'GOLD'
                        WHEN @points > 0    THEN 'SILVER'
                        ELSE 'NONE'
                    END;

        INSERT INTO rpt.loyalty_points
            (customer_id, order_count, total_spend, avg_order_amount, points, tier)
        VALUES (@customer_id, @order_count, @spend, @avg_order, @points, @tier);

        FETCH NEXT FROM customer_cursor INTO @customer_id;
    END

    CLOSE customer_cursor;
    DEALLOCATE customer_cursor;
END
