-- If @LineageKey is NULL and staging has rows, the INSERT (NOT NULL Lineage Key) fails under
-- XACT_ABORT and everything rolls back; if staging is empty nothing is closed off or inserted.
-- Either way, with no lineage key the table keeps its prior state.
with prior as (
    select * from {{ ref('stg_stock_item') }}
),

staging as (
    select * from {{ ref('stg_stockitem_staging') }}
),

lk as (
    select "Lineage Key" from {{ ref('int_stock_item_lineage_key') }}
),

rows_to_close_off as (
    select "WWI Stock Item ID", min("Valid From") as "Valid From"
    from staging
    where exists (select 1 from lk)
    group by "WWI Stock Item ID"
),

updated as (
    select
        p."Stock Item Key",
        p."WWI Stock Item ID",
        p."Stock Item",
        p."Color",
        p."Selling Package",
        p."Buying Package",
        p."Brand",
        p."Size",
        p."Lead Time Days",
        p."Quantity Per Outer",
        p."Is Chiller Stock",
        p."Barcode",
        p."Tax Rate",
        p."Unit Price",
        p."Recommended Retail Price",
        p."Typical Weight Per Unit",
        p."Photo",
        p."Valid From",
        -- @EndOfTime = 9999-12-31 23:59:59.9999999 (DuckDB stores microseconds)
        case
            when r."WWI Stock Item ID" is not null
             and p."Valid To" >= timestamp '9999-12-31 23:59:59.999999'
            then r."Valid From"
            else p."Valid To"
        end as "Valid To",
        p."Lineage Key"
    from prior p
    left join rows_to_close_off r
        on p."WWI Stock Item ID" = r."WWI Stock Item ID"
),

inserted as (
    select
        -- IDENTITY: emulated as max + row_number (declared not compared)
        cast(coalesce((select max("Stock Item Key") from prior), 0)
             + row_number() over (order by s."Stock Item Staging Key") as integer) as "Stock Item Key",
        s."WWI Stock Item ID",
        s."Stock Item",
        s."Color",
        s."Selling Package",
        s."Buying Package",
        s."Brand",
        s."Size",
        s."Lead Time Days",
        s."Quantity Per Outer",
        s."Is Chiller Stock",
        s."Barcode",
        s."Tax Rate",
        s."Unit Price",
        s."Recommended Retail Price",
        s."Typical Weight Per Unit",
        s."Photo",
        s."Valid From",
        s."Valid To",
        cast(lk."Lineage Key" as integer) as "Lineage Key"
    from staging s
    cross join lk
)

select * from updated
union all
select * from inserted
