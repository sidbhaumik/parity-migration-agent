select
    customer_id,
    first_name,
    last_name,
    email,
    region,
    signup_date,
    is_active
from {{ source('legacy', 'customers') }}
