with prior as (
    select * from {{ ref('stg_city') }}
),

staging as (
    select * from {{ ref('stg_city_staging') }}
),

rows_to_close_off as (
    select "WWI City ID", min("Valid From") as "Valid From"
    from staging
    group by "WWI City ID"
),

updated as (
    select
        p."City Key",
        p."WWI City ID",
        p."City",
        p."State Province",
        p."Country",
        p."Continent",
        p."Sales Territory",
        p."Region",
        p."Subregion",
        p."Latest Recorded Population",
        p."Valid From",
        -- @EndOfTime = 9999-12-31 23:59:59.9999999 (DuckDB stores microseconds)
        case
            when r."WWI City ID" is not null
             and p."Valid To" >= timestamp '9999-12-31 23:59:59.999999'
            then r."Valid From"
            else p."Valid To"
        end as "Valid To",
        p."Lineage Key"
    from prior p
    left join rows_to_close_off r
        on p."WWI City ID" = r."WWI City ID"
),

inserted as (
    select
        -- IDENTITY: emulated as max + row_number (declared not compared)
        cast(coalesce((select max("City Key") from prior), 0)
             + row_number() over (order by s."City Staging Key") as integer) as "City Key",
        s."WWI City ID",
        s."City",
        s."State Province",
        s."Country",
        s."Continent",
        s."Sales Territory",
        s."Region",
        s."Subregion",
        s."Latest Recorded Population",
        s."Valid From",
        s."Valid To",
        cast((select "Lineage Key" from {{ ref('int_city_lineage_key') }}) as integer) as "Lineage Key"
    from staging s
)

select * from updated
union all
select * from inserted
