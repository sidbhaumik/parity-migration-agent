select
    e."Table Name",
    case when lower(rtrim(e."Table Name")) = 'sale'
         then (select "Source System Cutoff Time" from {{ ref('int_sale_lineage_key') }})
         else e."Cutoff Time" end as "Cutoff Time"
from {{ ref('stg_etl_cutoff') }} e
