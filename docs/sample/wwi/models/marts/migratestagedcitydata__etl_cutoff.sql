select
    e."Table Name",
    case when lower(rtrim(e."Table Name")) = 'city'
         then (select "Source System Cutoff Time" from {{ ref('int_city_lineage_key') }})
         else e."Cutoff Time" end as "Cutoff Time"
from {{ ref('stg_etl_cutoff') }} e
