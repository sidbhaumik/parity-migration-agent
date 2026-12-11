select
    return_id,
    order_line_id,
    return_date,
    quantity,
    refund_amount
from {{ source('legacy', 'returns') }}
