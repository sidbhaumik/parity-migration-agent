select
    "Supplier Key",
    "WWI Supplier ID",
    "Supplier",
    "Category",
    "Primary Contact",
    "Supplier Reference",
    "Payment Days",
    "Postal Code",
    "Valid From",
    "Valid To",
    "Lineage Key"
from {{ source('legacy_dimension', 'supplier') }}
