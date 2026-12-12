select
    cast(c.customer_id as integer) as customer_id,
    c.first_name || ' ' || c.last_name as full_name,  -- NULL if either part is NULL (T-SQL + semantics)
    lower(ltrim(rtrim(c.email, ' '), ' ')) as email,
    -- SQL Server UPPER leaves 'ß' unchanged; DuckDB maps it to 'ẞ'. Protect it with a
    -- private-use placeholder around upper().
    replace(
        upper(replace(ltrim(rtrim(c.region, ' '), ' '), 'ß', chr(983040))),
        chr(983040), 'ß'
    ) as region,
    cast(year(cast(c.signup_date as date)) as integer) as signup_year
from {{ ref('stg_customers') }} as c
where cast(c.is_active as integer) = 1
