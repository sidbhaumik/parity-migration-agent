-- Fact.Movement final state after MERGE on [WWI Stock Item Transaction ID]:
--   prior rows with a staged match -> updated from staging (keys looked up), Lineage Key = @LineageKey
--   prior rows without a match     -> unchanged
--   staged rows without a match    -> inserted; Movement Key is IDENTITY (not compared),
--                                     continued from the prior max.
-- MERGE matching uses '=', so NULL transaction IDs never match.
with prior as (
    select * from {{ ref('stg_movement') }}
),

ms as (
    select * from {{ ref('int_movement_staging_keyed') }}
),

lk as (
    select "Lineage Key" from {{ ref('int_movement_lineage_key') }}
),

updated as (
    select
        p."Movement Key",
        ms."Date Key",
        ms."Stock Item Key",
        ms."Customer Key",
        ms."Supplier Key",
        ms."Transaction Type Key",
        p."WWI Stock Item Transaction ID",
        ms."WWI Invoice ID",
        ms."WWI Purchase Order ID",
        ms."Quantity",
        cast((select "Lineage Key" from lk) as integer) as "Lineage Key"
    from prior p
    join ms on p."WWI Stock Item Transaction ID" = ms."WWI Stock Item Transaction ID"
),

kept as (
    select p.*
    from prior p
    where not exists (
        select 1 from ms
        where ms."WWI Stock Item Transaction ID" = p."WWI Stock Item Transaction ID"
    )
),

inserted as (
    select
        cast(coalesce((select max("Movement Key") from prior), 0)
             + row_number() over (order by ms."Movement Staging Key") as bigint) as "Movement Key",
        ms."Date Key",
        ms."Stock Item Key",
        ms."Customer Key",
        ms."Supplier Key",
        ms."Transaction Type Key",
        ms."WWI Stock Item Transaction ID",
        ms."WWI Invoice ID",
        ms."WWI Purchase Order ID",
        ms."Quantity",
        cast((select "Lineage Key" from lk) as integer) as "Lineage Key"
    from ms
    where not exists (
        select 1 from prior p
        where p."WWI Stock Item Transaction ID" = ms."WWI Stock Item Transaction ID"
    )
)

select * from kept
union all
select * from updated
union all
select * from inserted
