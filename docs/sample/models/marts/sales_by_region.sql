-- rpt.sales_by_region: revenue by normalised customer region, excluding cancelled orders.
with joined as (
    select
        -- SQL Server UPPER leaves U+00DF (sharp s) unchanged; DuckDB maps it to U+1E9E.
        -- Protect it with a private-use placeholder around upper().
        replace(
            upper(replace(ltrim(rtrim(c.region, ' '), ' '), 'ß', chr(57344))),
            chr(57344), 'ß'
        ) as region,
        o.order_id,
        c.customer_id,
        ol.quantity,
        -- exact decimal numerator; the /100 is applied after summing (exact in T-SQL too)
        cast(ol.quantity as decimal(10, 0)) * ol.unit_price
            * (100 - coalesce(ol.discount_pct, 0)) as revenue_x100
    from {{ ref('stg_orders') }} as o
    inner join {{ ref('stg_customers') }} as c
        on c.customer_id = o.customer_id
    inner join {{ ref('stg_order_lines') }} as ol
        on ol.order_id = o.order_id
    -- SQL Server default collation: case-insensitive, trailing spaces ignored
    where lower(rtrim(o.status, ' ')) <> 'cancelled'
)

select
    cast(region as varchar) as region,
    cast(count(distinct order_id) as integer) as order_count,
    cast(count(distinct customer_id) as integer) as customer_count,
    cast(sum(quantity) as integer) as units_sold,
    cast(round(cast(sum(revenue_x100) as decimal(30, 4)) * 0.01, 2) as decimal(12, 2)) as gross_revenue
from joined
group by region
