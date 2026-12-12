select
    "City Key",
    "WWI City ID",
    "City",
    "State Province",
    "Country",
    "Continent",
    "Sales Territory",
    "Region",
    "Subregion",
    "Latest Recorded Population",
    "Valid From",
    "Valid To",
    "Lineage Key"
from {{ source('legacy_dimension', 'city') }}
