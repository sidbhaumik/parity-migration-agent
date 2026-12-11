-- 07 usp_compute_loyalty_points (cursor loop -> one set-based pass)
-- The average must round half away from zero on the exact decimal value. DuckDB divides
-- decimals in floating point (56.025 would become 56.02), so it is computed in integer cents.
with order_counts as (
    select customer_id, count(*) as order_count
    from {{ ref('stg_orders') }}
    where not is_cancelled
    group by customer_id
),

spend as (
    select o.customer_id, sum(ol.quantity * ol.unit_price) as total_spend
    from {{ ref('stg_orders') }} as o
    inner join {{ ref('stg_order_lines') }} as ol
        on ol.order_id = o.order_id
    where not o.is_cancelled
    group by o.customer_id
),

base as (
    select
        c.customer_id,
        coalesce(oc.order_count, 0) as order_count,
        cast(coalesce(s.total_spend, 0) as decimal(12, 2)) as total_spend
    from {{ ref('stg_customers') }} as c
    left join order_counts as oc
        on oc.customer_id = c.customer_id
    left join spend as s
        on s.customer_id = c.customer_id
    where c.is_active
),

scored as (
    select
        *,
        cast(total_spend * 100 as bigint) as spend_cents,
        cast(floor(total_spend * 0.1) as integer) as points
    from base
)

select
    customer_id,
    cast(order_count as integer) as order_count,
    total_spend,
    cast(
        case
            when order_count = 0 then 0
            else cast(
                sign(spend_cents) * ((abs(spend_cents) * 2 + order_count) // (2 * order_count))
                as decimal(14, 0)
            ) * 0.01
        end as decimal(12, 2)
    ) as avg_order_amount,
    points,
    case
        when points >= 100 then 'PLATINUM'
        when points >= 20 then 'GOLD'
        when points > 0 then 'SILVER'
        else 'NONE'
    end as tier
from scored
