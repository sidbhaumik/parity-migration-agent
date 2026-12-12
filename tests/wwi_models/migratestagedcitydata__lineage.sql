-- Hand-written test model for the WWI harness tests (tests/test_wwi.py). Not shown to the agent.
with k as (
    select max("Lineage Key") as k from {{ source('legacy_integration', 'lineage') }}
    where lower(rtrim("Table Name")) = 'city' and "Data Load Completed" is null
)
select l."Lineage Key", l."Data Load Started", l."Table Name",
       case when l."Lineage Key" = (select k from k) then now()::timestamp else l."Data Load Completed" end as "Data Load Completed",
       case when l."Lineage Key" = (select k from k) then true else l."Was Successful" end as "Was Successful",
       l."Source System Cutoff Time"
from {{ source('legacy_integration', 'lineage') }} l
