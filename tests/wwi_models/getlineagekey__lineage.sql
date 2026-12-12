-- Hand-written test model for the WWI harness tests (tests/test_wwi.py). Not shown to the agent.
select "Lineage Key", "Data Load Started", "Table Name", "Data Load Completed", "Was Successful",
       "Source System Cutoff Time"
from {{ source('legacy_integration', 'lineage') }}
union all
select 0, now()::timestamp, '{{ var("TableName") }}', null, false, cast('{{ var("NewCutoffTime") }}'[:26] as timestamp)
