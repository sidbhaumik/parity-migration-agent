select
    "Movement Key",
    "Date Key",
    "Stock Item Key",
    "Customer Key",
    "Supplier Key",
    "Transaction Type Key",
    "WWI Stock Item Transaction ID",
    "WWI Invoice ID",
    "WWI Purchase Order ID",
    "Quantity",
    "Lineage Key"
from {{ source('legacy_fact', 'movement') }}
