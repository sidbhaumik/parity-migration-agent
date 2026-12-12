select
    order_id,
    customer_id,
    order_date,
    status,
    channel,
    shipping_fee
from {{ source('legacy', 'orders') }}
