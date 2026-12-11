/*
  usp_load_active_customers
  Difficulty 1: plain INSERT ... SELECT.
  Rebuilds the active customer list with cleaned names, emails and regions.
*/
CREATE OR ALTER PROCEDURE dbo.usp_load_active_customers
AS
BEGIN
    SET NOCOUNT ON;

    TRUNCATE TABLE rpt.active_customers;

    INSERT INTO rpt.active_customers (customer_id, full_name, email, region, signup_year)
    SELECT
        c.customer_id,
        c.first_name + ' ' + c.last_name,          -- NULL if either part is NULL
        LOWER(LTRIM(RTRIM(c.email))),
        UPPER(LTRIM(RTRIM(c.region))),
        YEAR(c.signup_date)
    FROM dbo.customers AS c
    WHERE c.is_active = 1;
END
