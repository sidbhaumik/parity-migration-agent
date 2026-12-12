-- Movement_Staging after the dimension-key UPDATE.
-- Each key = TOP(1) dimension row valid at [Last Modifed When]
-- (LMW > Valid From AND LMW <= Valid To) ORDER BY [Valid From]; 0 when none (COALESCE).
-- UNRESOLVED: ties on Valid From are non-deterministic in T-SQL (TOP(1) without a unique
-- ORDER BY). Hypothesis used here: the first row in table scan (storage/insertion) order
-- among the earliest-Valid-From rows wins; scan order captured with row_number() over ().
with s as (
    select * from {{ ref('stg_movement_staging') }}
),

si as (select *, row_number() over () as scan_rn from {{ ref('stg_stock_item') }}),
cu as (select *, row_number() over () as scan_rn from {{ ref('stg_customer') }}),
su as (select *, row_number() over () as scan_rn from {{ ref('stg_supplier') }}),
tt as (select *, row_number() over () as scan_rn from {{ ref('stg_transaction_type') }}),

item_p as (
    select s."Movement Staging Key" as sk, d."Stock Item Key" as k,
           row_number() over (partition by s."Movement Staging Key"
                              order by d."Valid From", d.scan_rn) as rn
    from s join si d
      on d."WWI Stock Item ID" = s."WWI Stock Item ID"
     and s."Last Modifed When" > d."Valid From"
     and s."Last Modifed When" <= d."Valid To"
),
cust_p as (
    select s."Movement Staging Key" as sk, d."Customer Key" as k,
           row_number() over (partition by s."Movement Staging Key"
                              order by d."Valid From", d.scan_rn) as rn
    from s join cu d
      on d."WWI Customer ID" = s."WWI Customer ID"
     and s."Last Modifed When" > d."Valid From"
     and s."Last Modifed When" <= d."Valid To"
),
supp_p as (
    select s."Movement Staging Key" as sk, d."Supplier Key" as k,
           row_number() over (partition by s."Movement Staging Key"
                              order by d."Valid From", d.scan_rn) as rn
    from s join su d
      on d."WWI Supplier ID" = s."WWI Supplier ID"
     and s."Last Modifed When" > d."Valid From"
     and s."Last Modifed When" <= d."Valid To"
),
tt_p as (
    select s."Movement Staging Key" as sk, d."Transaction Type Key" as k,
           row_number() over (partition by s."Movement Staging Key"
                              order by d."Valid From", d.scan_rn) as rn
    from s join tt d
      on d."WWI Transaction Type ID" = s."WWI Transaction Type ID"
     and s."Last Modifed When" > d."Valid From"
     and s."Last Modifed When" <= d."Valid To"
)

select
    s."Movement Staging Key",
    s."Date Key",
    cast(coalesce(ip.k, 0) as integer) as "Stock Item Key",
    cast(coalesce(cp.k, 0) as integer) as "Customer Key",
    cast(coalesce(sp.k, 0) as integer) as "Supplier Key",
    cast(coalesce(tp.k, 0) as integer) as "Transaction Type Key",
    s."WWI Stock Item Transaction ID",
    s."WWI Invoice ID",
    s."WWI Purchase Order ID",
    s."Quantity",
    s."WWI Stock Item ID",
    s."WWI Customer ID",
    s."WWI Supplier ID",
    s."WWI Transaction Type ID",
    s."Last Modifed When"
from s
left join item_p ip on ip.sk = s."Movement Staging Key" and ip.rn = 1
left join cust_p cp on cp.sk = s."Movement Staging Key" and cp.rn = 1
left join supp_p sp on sp.sk = s."Movement Staging Key" and sp.rn = 1
left join tt_p   tp on tp.sk = s."Movement Staging Key" and tp.rn = 1
