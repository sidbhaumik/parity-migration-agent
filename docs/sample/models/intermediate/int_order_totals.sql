-- #order_totals: value of each non-cancelled order that has lines.
-- Legacy status <> 'cancelled' uses a case-insensitive collation that ignores trailing spaces.
select
    o.order_id,
    o.customer_id,
    sum(ol.quantity * ol.unit_price) as order_amount
from {{ ref('stg_orders') }} as o
inner join {{ ref('stg_order_lines') }} as ol
    on ol.order_id = o.order_id
where lower(rtrim(o.status)) <> 'cancelled'
group by o.order_id, o.customer_id
