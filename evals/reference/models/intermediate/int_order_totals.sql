-- usp_customer_net_value step 1 (#order_totals): non-cancelled orders that have lines.
select
    o.order_id,
    o.customer_id,
    sum(ol.quantity * ol.unit_price) as order_amount
from {{ ref('stg_orders') }} as o
inner join {{ ref('stg_order_lines') }} as ol
    on ol.order_id = o.order_id
where not o.is_cancelled
group by o.order_id, o.customer_id
