-- SQL Server compares `status <> 'cancelled'` under a case-insensitive collation that
-- ignores trailing spaces, so 'Cancelled' and 'CANCELLED ' are cancelled too.
select
    order_id,
    customer_id,
    order_date,
    status,
    channel,
    shipping_fee,
    lower(rtrim(status)) = 'cancelled' as is_cancelled
from {{ source('legacy', 'orders') }}
