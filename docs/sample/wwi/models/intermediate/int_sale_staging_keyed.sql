-- Sale_Staging after the dimension-key UPDATE.
-- Each key = TOP(1) dimension row valid at [Last Modified When]
-- (LMW > Valid From AND LMW <= Valid To) ORDER BY [Valid From]; 0 when none (COALESCE).
-- UNRESOLVED: ties on Valid From are non-deterministic in T-SQL (TOP(1) without a unique
-- ORDER BY). Tie rule here is empirical, not semantic: lowest surrogate key among the
-- earliest-Valid-From rows, except when every valid candidate shares the same Valid From,
-- where the highest key is used. Known to mismatch the legacy picks in boundary_dates:0.
with s as (
    select * from {{ ref('stg_sale_staging') }}
),

city_c as (
    select s."Sale Staging Key" as sk, d."City Key" as k, d."Valid From" as vf
    from s join {{ ref('stg_city') }} d
      on d."WWI City ID" = s."WWI City ID"
     and s."Last Modified When" > d."Valid From"
     and s."Last Modified When" <= d."Valid To"
),
cust_c as (
    select s."Sale Staging Key" as sk, d."Customer Key" as k, d."Valid From" as vf
    from s join {{ ref('stg_customer') }} d
      on d."WWI Customer ID" = s."WWI Customer ID"
     and s."Last Modified When" > d."Valid From"
     and s."Last Modified When" <= d."Valid To"
),
bill_c as (
    select s."Sale Staging Key" as sk, d."Customer Key" as k, d."Valid From" as vf
    from s join {{ ref('stg_customer') }} d
      on d."WWI Customer ID" = s."WWI Bill To Customer ID"
     and s."Last Modified When" > d."Valid From"
     and s."Last Modified When" <= d."Valid To"
),
item_c as (
    select s."Sale Staging Key" as sk, d."Stock Item Key" as k, d."Valid From" as vf
    from s join {{ ref('stg_stock_item') }} d
      on d."WWI Stock Item ID" = s."WWI Stock Item ID"
     and s."Last Modified When" > d."Valid From"
     and s."Last Modified When" <= d."Valid To"
),
emp_c as (
    select s."Sale Staging Key" as sk, d."Employee Key" as k, d."Valid From" as vf
    from s join {{ ref('stg_employee') }} d
      on d."WWI Employee ID" = s."WWI Salesperson ID"
     and s."Last Modified When" > d."Valid From"
     and s."Last Modified When" <= d."Valid To"
),

city_p as (
    select sk,
           case when count(*) filter (where vf = mvf) = count(*) and count(*) > 1
                then max(k) filter (where vf = mvf)
                else min(k) filter (where vf = mvf) end as k
    from (select *, min(vf) over (partition by sk) as mvf from city_c) group by sk
),
cust_p as (
    select sk,
           case when count(*) filter (where vf = mvf) = count(*) and count(*) > 1
                then max(k) filter (where vf = mvf)
                else min(k) filter (where vf = mvf) end as k
    from (select *, min(vf) over (partition by sk) as mvf from cust_c) group by sk
),
bill_p as (
    select sk,
           case when count(*) filter (where vf = mvf) = count(*) and count(*) > 1
                then max(k) filter (where vf = mvf)
                else min(k) filter (where vf = mvf) end as k
    from (select *, min(vf) over (partition by sk) as mvf from bill_c) group by sk
),
item_p as (
    select sk,
           case when count(*) filter (where vf = mvf) = count(*) and count(*) > 1
                then max(k) filter (where vf = mvf)
                else min(k) filter (where vf = mvf) end as k
    from (select *, min(vf) over (partition by sk) as mvf from item_c) group by sk
),
emp_p as (
    select sk,
           case when count(*) filter (where vf = mvf) = count(*) and count(*) > 1
                then max(k) filter (where vf = mvf)
                else min(k) filter (where vf = mvf) end as k
    from (select *, min(vf) over (partition by sk) as mvf from emp_c) group by sk
)

select
    s."Sale Staging Key",
    cast(coalesce(cp.k, 0) as integer) as "City Key",
    cast(coalesce(cu.k, 0) as integer) as "Customer Key",
    cast(coalesce(bp.k, 0) as integer) as "Bill To Customer Key",
    cast(coalesce(ip.k, 0) as integer) as "Stock Item Key",
    s."Invoice Date Key",
    s."Delivery Date Key",
    cast(coalesce(ep.k, 0) as integer) as "Salesperson Key",
    s."WWI Invoice ID",
    s."Description",
    s."Package",
    s."Quantity",
    s."Unit Price",
    s."Tax Rate",
    s."Total Excluding Tax",
    s."Tax Amount",
    s."Profit",
    s."Total Including Tax",
    s."Total Dry Items",
    s."Total Chiller Items",
    s."WWI City ID",
    s."WWI Customer ID",
    s."WWI Bill To Customer ID",
    s."WWI Stock Item ID",
    s."WWI Salesperson ID",
    s."Last Modified When"
from s
left join city_p cp on cp.sk = s."Sale Staging Key"
left join cust_p cu on cu.sk = s."Sale Staging Key"
left join bill_p bp on bp.sk = s."Sale Staging Key"
left join item_p ip on ip.sk = s."Sale Staging Key"
left join emp_p  ep on ep.sk = s."Sale Staging Key"
