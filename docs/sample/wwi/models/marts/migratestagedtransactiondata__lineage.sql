with prior as (
    select * from {{ ref('stg_lineage') }}
),

lk as (
    select "Lineage Key" from {{ ref('int_transaction_lineage_key') }}
)

select
    p."Lineage Key",
    p."Data Load Started",
    p."Table Name",
    -- SYSDATETIME(): compared as NULL / not NULL only
    case when lk."Lineage Key" is not null
         then cast(current_timestamp as timestamp)
         else p."Data Load Completed" end as "Data Load Completed",
    case when lk."Lineage Key" is not null then true
         else p."Was Successful" end as "Was Successful",
    p."Source System Cutoff Time"
from prior p
left join lk on p."Lineage Key" = lk."Lineage Key"
