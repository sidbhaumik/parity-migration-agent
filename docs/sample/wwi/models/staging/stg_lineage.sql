select
    "Lineage Key",
    "Data Load Started",
    "Table Name",
    "Data Load Completed",
    "Was Successful",
    "Source System Cutoff Time"
from {{ source('legacy_integration', 'lineage') }}
