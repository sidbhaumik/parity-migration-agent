select
    "Table Name",
    "Cutoff Time"
from {{ source('legacy_integration', 'etl_cutoff') }}
