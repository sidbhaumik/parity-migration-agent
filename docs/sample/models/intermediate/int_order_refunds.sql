-- #order_refunds: refunds per order; missing refund_amount = full refund of the returned units.
-- ISNULL(a, b) takes a's type DECIMAL(10,2); fallback cast to it (same scale, no rounding).
select
    ol.order_id,
    sum(coalesce(r.refund_amount, cast(r.quantity * ol.unit_price as decimal(10, 2)))) as refund_amount
from {{ ref('stg_returns') }} as r
inner join {{ ref('stg_order_lines') }} as ol
    on ol.order_line_id = r.order_line_id
group by ol.order_id
