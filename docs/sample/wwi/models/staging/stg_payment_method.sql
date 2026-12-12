select
    "Payment Method Key",
    "WWI Payment Method ID",
    "Payment Method",
    "Valid From",
    "Valid To",
    "Lineage Key"
from {{ source('legacy_dimension', 'payment_method') }}
