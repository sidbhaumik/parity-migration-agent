select
    "City Staging Key",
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
    "Valid To"
from {{ source('legacy_integration', 'city_staging') }}
