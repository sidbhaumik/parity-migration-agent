with prior as (
    select * from {{ ref('stg_lineage') }}
),

new_row as (
    select
        -- IDENTITY value: emulated as max + 1 (declared not compared)
        cast(coalesce((select max("Lineage Key") from prior), 0) + 1 as integer) as "Lineage Key",
        -- SYSDATETIME(): compared as NULL / not NULL only
        cast(current_timestamp as timestamp) as "Data Load Started",
        cast('{{ var("TableName") }}' as varchar) as "Table Name",
        cast(null as timestamp) as "Data Load Completed",
        false as "Was Successful",
        cast('{{ var("NewCutoffTime") }}' as timestamp) as "Source System Cutoff Time"
)

select
    "Lineage Key",
    "Data Load Started",
    "Table Name",
    "Data Load Completed",
    "Was Successful",
    "Source System Cutoff Time"
from prior
union all
select * from new_row
