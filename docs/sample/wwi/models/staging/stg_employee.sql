select
    "Employee Key",
    "WWI Employee ID",
    "Employee",
    "Preferred Name",
    "Is Salesperson",
    "Photo",
    "Valid From",
    "Valid To",
    "Lineage Key"
from {{ source('legacy_dimension', 'employee') }}
