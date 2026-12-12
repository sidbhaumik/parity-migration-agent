-- Fact.Transaction final state: all prior rows (plain INSERT, nothing deleted) plus every
-- staged row with looked-up keys and the open Transaction lineage key.
-- Transaction Key is IDENTITY (not compared): continued from the prior max.
with prior as (
    select * from {{ ref('stg_transaction') }}
),

lk as (
    select "Lineage Key" from {{ ref('int_transaction_lineage_key') }}
),

inserted as (
    select
        cast(coalesce((select max("Transaction Key") from prior), 0)
             + row_number() over (order by s."Transaction Staging Key") as bigint) as "Transaction Key",
        s."Date Key",
        s."Customer Key",
        s."Bill To Customer Key",
        s."Supplier Key",
        s."Transaction Type Key",
        s."Payment Method Key",
        s."WWI Customer Transaction ID",
        s."WWI Supplier Transaction ID",
        s."WWI Invoice ID",
        s."WWI Purchase Order ID",
        s."Supplier Invoice Number",
        s."Total Excluding Tax",
        s."Tax Amount",
        s."Total Including Tax",
        s."Outstanding Balance",
        s."Is Finalized",
        cast((select "Lineage Key" from lk) as integer) as "Lineage Key"
    from {{ ref('int_transaction_staging_keyed') }} s
)

select * from prior
union all
select * from inserted
