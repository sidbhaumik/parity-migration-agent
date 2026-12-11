-- 03 usp_order_size_bands
-- ISNULL(channel, 'unknown') takes the type of channel, VARCHAR(6), so the default is
-- truncated to 'unknow'. SQL Server integer division truncates toward zero; so does `//`.
with order_units as (
    select
        o.order_id,
        o.channel,
        o.shipping_fee,
        count(ol.order_line_id) as line_count,
        coalesce(sum(ol.quantity), 0) as total_units
    from {{ ref('stg_orders') }} as o
    left join {{ ref('stg_order_lines') }} as ol
        on ol.order_id = o.order_id
    group by o.order_id, o.channel, o.shipping_fee
)

select
    order_id,
    coalesce(channel, substr('unknown', 1, 6)) as channel,
    cast(line_count as integer) as line_count,
    cast(total_units as integer) as total_units,
    cast(case when line_count = 0 then 0 else total_units // line_count end as integer)
        as avg_units_per_line,
    cast(coalesce(shipping_fee, 0) as decimal(10, 2)) as shipping_fee,
    case
        when total_units >= 20 then 'LARGE'
        when total_units >= 5 then 'MEDIUM'
        else 'SMALL'
    end as size_band
from order_units
