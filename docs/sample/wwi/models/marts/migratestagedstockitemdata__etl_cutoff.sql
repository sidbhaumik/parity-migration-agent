-- With no open 'Stock Item' lineage row the update would set NULL into a NOT NULL column and
-- roll back, so the prior value is kept.
with lk as (
    select "Source System Cutoff Time" from {{ ref('int_stock_item_lineage_key') }}
)

select
    e."Table Name",
    case when lower(rtrim(e."Table Name")) = 'stock item' and exists (select 1 from lk)
         then (select "Source System Cutoff Time" from lk)
         else e."Cutoff Time" end as "Cutoff Time"
from {{ ref('stg_etl_cutoff') }} e
