select
    "Customer Key",
    "WWI Customer ID",
    "Customer",
    "Bill To Customer",
    "Category",
    "Buying Group",
    "Primary Contact",
    "Postal Code",
    "Valid From",
    "Valid To",
    "Lineage Key"
from {{ source('legacy_dimension', 'customer') }}
