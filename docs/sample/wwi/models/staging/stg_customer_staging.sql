select
    "Customer Staging Key",
    "WWI Customer ID",
    "Customer",
    "Bill To Customer",
    "Category",
    "Buying Group",
    "Primary Contact",
    "Postal Code",
    "Valid From",
    "Valid To"
from {{ source('legacy_integration', 'customer_staging') }}
