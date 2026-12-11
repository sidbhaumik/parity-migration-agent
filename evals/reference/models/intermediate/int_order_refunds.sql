-- usp_customer_net_value step 2 (#order_refunds): all orders, cancelled or not.
-- A NULL refund amount means a full refund of the returned units.
select
    ol.order_id,
    sum(coalesce(r.refund_amount, r.quantity * ol.unit_price)) as refund_amount
from {{ ref('stg_returns') }} as r
inner join {{ ref('stg_order_lines') }} as ol
    on ol.order_line_id = r.order_line_id
group by ol.order_id
