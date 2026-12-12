-- Set-based rewrite of the legacy cursor loop over active customers.
-- Legacy status <> 'cancelled' uses a case-insensitive collation that ignores trailing spaces.
with active as (
    select cast(customer_id as integer) as customer_id
    from {{ ref('stg_customers') }}
    where cast(is_active as integer) = 1
),

counts as (
    select customer_id, count(*) as order_count
    from {{ ref('stg_orders') }}
    where lower(rtrim(status, ' ')) <> 'cancelled'
    group by customer_id
),

spend as (
    select o.customer_id, sum(ol.quantity * ol.unit_price) as spend
    from {{ ref('stg_orders') }} as o
    inner join {{ ref('stg_order_lines') }} as ol
        on ol.order_id = o.order_id
    where lower(rtrim(o.status, ' ')) <> 'cancelled'
    group by o.customer_id
),

base as (
    select
        a.customer_id,
        cast(coalesce(c.order_count, 0) as bigint) as order_count,
        cast(coalesce(s.spend, 0) as decimal(12, 2)) as total_spend,
        -- exact integer cents to avoid float rounding
        cast(cast(coalesce(s.spend, 0) as decimal(12, 2)) * 100 as hugeint) as cents
    from active as a
    left join counts as c on c.customer_id = a.customer_id
    left join spend as s on s.customer_id = a.customer_id
),

calc as (
    select
        customer_id,
        order_count,
        total_spend,
        -- ROUND(@spend / @order_count, 2): half away from zero, exact
        case
            when order_count = 0 then cast(0 as hugeint)
            when cents >= 0 then (cents * 2 + order_count) // (2 * order_count)
            else -(((-cents) * 2 + order_count) // (2 * order_count))
        end as avg_cents,
        -- FLOOR(@spend / 10): floor toward negative infinity, exact
        case
            when cents >= 0 then cents // 1000
            else -(((-cents) + 999) // 1000)
        end as points
    from base
)

select
    cast(customer_id as integer) as customer_id,
    cast(order_count as integer) as order_count,
    total_spend,
    cast(cast(avg_cents as decimal(14, 0)) * 0.01 as decimal(12, 2)) as avg_order_amount,
    cast(points as integer) as points,
    cast(case
        when points >= 100 then 'PLATINUM'
        when points >= 20 then 'GOLD'
        when points > 0 then 'SILVER'
        else 'NONE'
    end as varchar) as tier
from calc
