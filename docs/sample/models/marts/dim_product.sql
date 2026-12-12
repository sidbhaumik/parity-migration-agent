-- Set-based rewrite of the MERGE in dbo.usp_upsert_dim_product: full final state of
-- rpt.dim_product = prior target rows (updated / retired / untouched) + inserted rows.
with src as (
    select
        p.product_id,
        -- SQL Server UPPER leaves 'ß' unchanged; DuckDB maps it to 'ẞ'. Protect it.
        replace(
            upper(replace(rtrim(p.sku, ' '), 'ß', chr(983040))),
            chr(983040), 'ß'
        )                                      as sku,
        p.product_name,
        coalesce(p.category, 'Uncategorized')  as category,
        p.unit_price                           as list_price
    from {{ ref('stg_products') }} as p
    where cast(p.is_discontinued as integer) = 0
),

tgt as (
    select * from {{ ref('stg_dim_product') }}
),

merged as (
    -- WHEN MATCHED: update only when something changed (collation: case-insensitive,
    -- trailing spaces ignored; a NULL target value makes <> UNKNOWN, i.e. not a change)
    select
        t.product_id,
        case when chg then s.sku          else t.sku          end as sku,
        case when chg then s.product_name else t.product_name end as product_name,
        case when chg then s.category     else t.category     end as category,
        case when chg then s.list_price   else t.list_price   end as list_price,
        case when chg then 1 else cast(t.is_current as integer) end as is_current,
        case when chg then 'UPDATE' else t.last_action end         as last_action
    from (
        select
            t.*,
            coalesce(
                   lower(rtrim(t.sku, ' '))          <> lower(rtrim(s.sku, ' '))
                or lower(rtrim(t.product_name, ' ')) <> lower(rtrim(s.product_name, ' '))
                or lower(rtrim(t.category, ' '))     <> lower(rtrim(s.category, ' '))
                or t.list_price                      <> s.list_price
                or cast(t.is_current as integer) = 0,
                false
            ) as chg,
            s.product_id as s_product_id
        from tgt as t
        inner join src as s
            on t.product_id = s.product_id
    ) as t
    inner join src as s
        on t.product_id = s.product_id

    union all

    -- WHEN NOT MATCHED BY SOURCE: retire
    select
        t.product_id,
        t.sku,
        t.product_name,
        t.category,
        t.list_price,
        0        as is_current,
        'RETIRE' as last_action
    from tgt as t
    where not exists (select 1 from src as s where s.product_id = t.product_id)

    union all

    -- WHEN NOT MATCHED BY TARGET: insert
    select
        s.product_id,
        s.sku,
        s.product_name,
        s.category,
        s.list_price,
        1        as is_current,
        'INSERT' as last_action
    from src as s
    where not exists (select 1 from tgt as t where t.product_id = s.product_id)
)

select
    cast(product_id as integer)        as product_id,
    cast(sku as varchar)               as sku,
    cast(product_name as varchar)      as product_name,
    cast(category as varchar)          as category,
    cast(list_price as decimal(10, 2)) as list_price,
    cast(is_current as integer)        as is_current,
    cast(last_action as varchar)       as last_action
from merged
