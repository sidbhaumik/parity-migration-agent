select
    "Transaction Type Key",
    "WWI Transaction Type ID",
    "Transaction Type",
    "Valid From",
    "Valid To",
    "Lineage Key"
from {{ source('legacy_dimension', 'transaction_type') }}
