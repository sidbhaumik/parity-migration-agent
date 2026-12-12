-- Hand-written test model for the WWI harness tests (tests/test_wwi.py). Not shown to the agent.
with lineage_key as (
    select max("Lineage Key") as k
    from {{ source('legacy_integration', 'lineage') }}
    where lower(rtrim("Table Name")) = 'city' and "Data Load Completed" is null
),
close_off as (
    select "WWI City ID", min("Valid From") as vf
    from {{ source('legacy_integration', 'city_staging') }}
    group by "WWI City ID"
),
existing as (
    select c."City Key", c."WWI City ID", c."City", c."State Province", c."Country", c."Continent",
           c."Sales Territory", c."Region", c."Subregion", c."Latest Recorded Population", c."Valid From",
           case when c."Valid To" = timestamp '9999-12-31 23:59:59.999999' and r.vf is not null
                then r.vf else c."Valid To" end as "Valid To",
           c."Lineage Key"
    from {{ source('legacy_dimension', 'city') }} c
    left join close_off r on r."WWI City ID" = c."WWI City ID"
),
added as (
    select cast(null as integer) as "City Key", s."WWI City ID", s."City", s."State Province", s."Country",
           s."Continent", s."Sales Territory", s."Region", s."Subregion", s."Latest Recorded Population",
           s."Valid From", s."Valid To", (select k from lineage_key) as "Lineage Key"
    from {{ source('legacy_integration', 'city_staging') }} s
)
select * from existing union all select * from added
