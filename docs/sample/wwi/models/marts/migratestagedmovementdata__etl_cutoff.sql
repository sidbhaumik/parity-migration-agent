-- Cutoff for 'Movement' (collation: case-insensitive, trailing spaces ignored) set to the
-- open lineage row's Source System Cutoff Time (NULL if there is no open lineage row).
select
    e."Table Name",
    case when lower(rtrim(e."Table Name")) = 'movement'
         then (select "Source System Cutoff Time" from {{ ref('int_movement_lineage_key') }})
         else e."Cutoff Time" end as "Cutoff Time"
from {{ ref('stg_etl_cutoff') }} e
