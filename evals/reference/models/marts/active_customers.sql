-- 01 usp_load_active_customers
select
    customer_id,
    first_name || ' ' || last_name as full_name,  -- NULL if either part is NULL, as in T-SQL +
    lower(ltrim(rtrim(email))) as email,
    upper(ltrim(rtrim(region))) as region,
    cast(year(signup_date) as integer) as signup_year
from {{ ref('stg_customers') }}
where is_active
