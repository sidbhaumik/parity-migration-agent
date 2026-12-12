with agg as (
    select
        o.order_id,
        o.channel,
        o.shipping_fee,
        count(ol.order_line_id) as line_count,
        sum(ol.quantity) as sum_qty
    from {{ ref('stg_orders') }} as o
    left join {{ ref('stg_order_lines') }} as ol
        on ol.order_id = o.order_id
    group by o.order_id, o.channel, o.shipping_fee
)

select
    cast(order_id as integer) as order_id,
    -- ISNULL takes the type of channel (VARCHAR(6)): 'unknown' truncates to 'unknow'
    cast(coalesce(channel, left('unknown', 6)) as varchar) as channel,
    cast(line_count as integer) as line_count,
    cast(coalesce(sum_qty, 0) as integer) as total_units,
    cast(case
        when line_count = 0 then 0
        else trunc(cast(sum_qty as double) / line_count)
    end as integer) as avg_units_per_line,
    cast(coalesce(shipping_fee, 0) as decimal(10, 2)) as shipping_fee,
    case
        when coalesce(sum_qty, 0) >= 20 then 'LARGE'
        when coalesce(sum_qty, 0) >= 5 then 'MEDIUM'
        else 'SMALL'
    end as size_band
from agg
