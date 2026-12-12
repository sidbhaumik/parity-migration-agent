-- Fact.Sale final state: prior rows whose invoice is not staged, plus every staged row
-- (with looked-up keys and the open Sale lineage key). Sale Key is IDENTITY (not compared):
-- continue from the prior max.
with prior as (
    select * from {{ ref('stg_sale') }}
),

kept as (
    select * from prior p
    where p."WWI Invoice ID" not in (
        select "WWI Invoice ID" from {{ ref('stg_sale_staging') }}
        where "WWI Invoice ID" is not null
    )
),

lk as (
    select "Lineage Key" from {{ ref('int_sale_lineage_key') }}
),

inserted as (
    select
        cast(coalesce((select max("Sale Key") from prior), 0)
             + row_number() over (order by s."Sale Staging Key") as bigint) as "Sale Key",
        s."City Key",
        s."Customer Key",
        s."Bill To Customer Key",
        s."Stock Item Key",
        s."Invoice Date Key",
        s."Delivery Date Key",
        s."Salesperson Key",
        s."WWI Invoice ID",
        s."Description",
        s."Package",
        s."Quantity",
        s."Unit Price",
        s."Tax Rate",
        s."Total Excluding Tax",
        s."Tax Amount",
        s."Profit",
        s."Total Including Tax",
        s."Total Dry Items",
        s."Total Chiller Items",
        (select "Lineage Key" from lk) as "Lineage Key"
    from {{ ref('int_sale_staging_keyed') }} s
)

select * from kept
union all
select * from inserted
