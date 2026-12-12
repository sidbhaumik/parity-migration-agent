-- @LineageKey: TOP(1) open City lineage row, highest key first.
-- Table Name compared case-insensitively / ignoring trailing spaces (SQL Server collation).
select
    "Lineage Key",
    "Source System Cutoff Time"
from {{ ref('stg_lineage') }}
where lower(rtrim("Table Name")) = 'city'
  and "Data Load Completed" is null
order by "Lineage Key" desc
limit 1
