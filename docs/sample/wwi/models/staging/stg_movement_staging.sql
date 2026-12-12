select
    "Movement Staging Key",
    "Date Key",
    "Stock Item Key",
    "Customer Key",
    "Supplier Key",
    "Transaction Type Key",
    "WWI Stock Item Transaction ID",
    "WWI Invoice ID",
    "WWI Purchase Order ID",
    "Quantity",
    "WWI Stock Item ID",
    "WWI Customer ID",
    "WWI Supplier ID",
    "WWI Transaction Type ID",
    "Last Modifed When"
from {{ source('legacy_integration', 'movement_staging') }}
