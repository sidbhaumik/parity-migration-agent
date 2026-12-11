-- 02 usp_sales_by_region
-- SQL Server's UPPER keeps 'ß'; DuckDB maps it to 'ẞ', so it is mapped back.
-- Inner joins drop orders with a NULL or unknown customer_id, as the procedure does.
-- Revenue stays in exact decimal arithmetic (`* 0.01`, not `/ 100`, which DuckDB would do in
-- floating point) and is rounded half away from zero to 2 places, like the insert into
-- DECIMAL(12, 2).
select
    replace(upper(ltrim(rtrim(c.region))), 'ẞ', 'ß') as region,
    cast(count(distinct o.order_id) as integer) as order_count,
    cast(count(distinct c.customer_id) as integer) as customer_count,
    cast(sum(ol.quantity) as integer) as units_sold,
    cast(
        round(
            cast(
                sum(ol.quantity * ol.unit_price * (100 - coalesce(ol.discount_pct, 0)))
                as decimal(18, 4)
            ) * 0.01,
            2
        ) as decimal(12, 2)
    ) as gross_revenue
from {{ ref('stg_orders') }} as o
inner join {{ ref('stg_customers') }} as c
    on c.customer_id = o.customer_id
inner join {{ ref('stg_order_lines') }} as ol
    on ol.order_id = o.order_id
where not o.is_cancelled
group by replace(upper(ltrim(rtrim(c.region))), 'ẞ', 'ß')
