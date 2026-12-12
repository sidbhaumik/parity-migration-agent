select
    product_id,
    sku,
    product_name,
    category,
    list_price,
    is_current,
    last_action
from {{ source('legacy_rpt', 'dim_product') }}
