select
    product_id,
    sku,
    product_name,
    category,
    unit_price,
    is_discontinued
from {{ source('legacy', 'products') }}
