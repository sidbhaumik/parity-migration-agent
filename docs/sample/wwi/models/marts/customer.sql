-- If @LineageKey is NULL, the INSERT (NOT NULL Lineage Key) or the ETL Cutoff update
-- (NOT NULL Cutoff Time) fails under XACT_ABORT and the transaction rolls back; when neither
-- runs on any row nothing changes either. So with no lineage key the table keeps its prior state.
with prior as (
    select * from {{ ref('stg_customer') }}
),

staging as (
    select * from {{ ref('stg_customer_staging') }}
),

lk as (
    select "Lineage Key" from {{ ref('int_customer_lineage_key') }}
),

rows_to_close_off as (
    select "WWI Customer ID", min("Valid From") as "Valid From"
    from staging
    where exists (select 1 from lk)
    group by "WWI Customer ID"
),

updated as (
    select
        p."Customer Key",
        p."WWI Customer ID",
        p."Customer",
        p."Bill To Customer",
        p."Category",
        p."Buying Group",
        p."Primary Contact",
        p."Postal Code",
        p."Valid From",
        -- @EndOfTime = 9999-12-31 23:59:59.9999999 (DuckDB stores microseconds)
        case
            when r."WWI Customer ID" is not null
             and p."Valid To" >= timestamp '9999-12-31 23:59:59.999999'
            then r."Valid From"
            else p."Valid To"
        end as "Valid To",
        p."Lineage Key"
    from prior p
    left join rows_to_close_off r
        on p."WWI Customer ID" = r."WWI Customer ID"
),

inserted as (
    select
        -- IDENTITY: emulated as max + row_number (declared not compared)
        cast(coalesce((select max("Customer Key") from prior), 0)
             + row_number() over (order by s."Customer Staging Key") as integer) as "Customer Key",
        s."WWI Customer ID",
        s."Customer",
        s."Bill To Customer",
        s."Category",
        s."Buying Group",
        s."Primary Contact",
        s."Postal Code",
        s."Valid From",
        s."Valid To",
        cast(lk."Lineage Key" as integer) as "Lineage Key"
    from staging s
    cross join lk
)

select * from updated
union all
select * from inserted
