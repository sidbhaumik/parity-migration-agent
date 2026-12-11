-- 06 usp_upsert_dim_product: the state of rpt.dim_product after the MERGE.
-- Change detection mirrors T-SQL exactly: string comparisons ignore case and trailing
-- spaces, and a comparison with a NULL is unknown (so a NULL category in the target never
-- counts as a change on its own).
with src as (
    select
        product_id,
        upper(rtrim(sku)) as sku,
        product_name,
        coalesce(category, 'Uncategorized') as category,
        unit_price as list_price
    from {{ ref('stg_products') }}
    where not is_discontinued
),

tgt as (
    select * from {{ source('legacy_rpt', 'dim_product') }}
),

joined as (
    select
        coalesce(s.product_id, t.product_id) as product_id,
        s.product_id is not null as in_source,
        t.product_id is not null as in_target,
        coalesce(
            lower(rtrim(t.sku)) <> lower(rtrim(s.sku))
            or lower(rtrim(t.product_name)) <> lower(rtrim(s.product_name))
            or lower(rtrim(t.category)) <> lower(rtrim(s.category))
            or t.list_price <> s.list_price
            or not t.is_current,
            false
        ) as changed,
        s.sku as s_sku,
        s.product_name as s_product_name,
        s.category as s_category,
        s.list_price as s_list_price,
        t.sku as t_sku,
        t.product_name as t_product_name,
        t.category as t_category,
        t.list_price as t_list_price,
        t.is_current as t_is_current,
        t.last_action as t_last_action
    from src as s
    full outer join tgt as t
        on t.product_id = s.product_id
)

select
    product_id,
    case when in_source and (changed or not in_target) then s_sku else t_sku end as sku,
    case when in_source and (changed or not in_target) then s_product_name else t_product_name end
        as product_name,
    case when in_source and (changed or not in_target) then s_category else t_category end
        as category,
    cast(
        case when in_source and (changed or not in_target) then s_list_price else t_list_price end
        as decimal(10, 2)
    ) as list_price,
    case
        when not in_source then false
        when changed or not in_target then true
        else t_is_current
    end as is_current,
    case
        when not in_source then 'RETIRE'
        when not in_target then 'INSERT'
        when changed then 'UPDATE'
        else t_last_action
    end as last_action
from joined
