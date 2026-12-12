-- Hand-written test model for the WWI harness tests (tests/test_wwi.py). Not shown to the agent.
with k as (
    select max("Lineage Key") as k from {{ source('legacy_integration', 'lineage') }}
    where lower(rtrim("Table Name")) = 'city' and "Data Load Completed" is null
),
cut as (
    select "Source System Cutoff Time" as t from {{ source('legacy_integration', 'lineage') }}
    where "Lineage Key" = (select k from k)
)
select e."Table Name",
       case when lower(rtrim(e."Table Name")) = 'city' then (select t from cut) else e."Cutoff Time" end as "Cutoff Time"
from {{ source('legacy_integration', 'etl_cutoff') }} e
