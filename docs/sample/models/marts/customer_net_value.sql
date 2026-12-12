with customer_totals as (
    select
        ot.customer_id,
        count(*) as order_count,
        sum(ot.order_amount) as gross_amount,
        sum(coalesce(rf.refund_amount, 0)) as refund_amount
    from {{ ref('int_order_totals') }} as ot
    inner join {{ ref('stg_customers') }} as c
        on c.customer_id = ot.customer_id
    left join {{ ref('int_order_refunds') }} as rf
        on rf.order_id = ot.order_id
    group by ot.customer_id
),

with_net as (
    select
        customer_id,
        order_count,
        gross_amount,
        refund_amount,
        cast(gross_amount - refund_amount as decimal(12, 2)) as net_amount
    from customer_totals
)

select
    cast(customer_id as integer) as customer_id,
    cast(order_count as integer) as order_count,
    cast(gross_amount as decimal(12, 2)) as gross_amount,
    cast(refund_amount as decimal(12, 2)) as refund_amount,
    net_amount,
    cast(case
        when net_amount >= 200 then 'GOLD'
        when net_amount >= 50 then 'SILVER'
        else 'BRONZE'
    end as varchar(10)) as value_tier
from with_net
