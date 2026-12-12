-- Transaction_Staging after the dimension-key UPDATE.
-- Each key = TOP(1) dimension row valid at [Last Modified When]
-- (LMW > Valid From AND LMW <= Valid To) ORDER BY [Valid From]; 0 when none (COALESCE).
-- UNRESOLVED: the legacy ORDER BY [Valid From] is not unique, so T-SQL TOP(1) is
-- non-deterministic when several valid dimension rows share the earliest Valid From.
-- This model adds a deterministic tie-breaker (lowest surrogate key). The legacy engine's
-- picks among ties in the duplicates seed set follow no rule based only on the tied rows
-- (the same tied pair resolves differently for different staged rows).
with s as (
    select * from {{ ref('stg_transaction_staging') }}
),

cands as (
    select 'cust' as dim, s."Transaction Staging Key" as sk, d."Customer Key" as k, d."Valid From" as vf
    from s join {{ ref('stg_customer') }} d
      on d."WWI Customer ID" = s."WWI Customer ID"
     and s."Last Modified When" > d."Valid From"
     and s."Last Modified When" <= d."Valid To"
    union all
    select 'bill', s."Transaction Staging Key", d."Customer Key", d."Valid From"
    from s join {{ ref('stg_customer') }} d
      on d."WWI Customer ID" = s."WWI Bill To Customer ID"
     and s."Last Modified When" > d."Valid From"
     and s."Last Modified When" <= d."Valid To"
    union all
    select 'supp', s."Transaction Staging Key", d."Supplier Key", d."Valid From"
    from s join {{ ref('stg_supplier') }} d
      on d."WWI Supplier ID" = s."WWI Supplier ID"
     and s."Last Modified When" > d."Valid From"
     and s."Last Modified When" <= d."Valid To"
    union all
    select 'tt', s."Transaction Staging Key", d."Transaction Type Key", d."Valid From"
    from s join {{ ref('stg_transaction_type') }} d
      on d."WWI Transaction Type ID" = s."WWI Transaction Type ID"
     and s."Last Modified When" > d."Valid From"
     and s."Last Modified When" <= d."Valid To"
    union all
    select 'pm', s."Transaction Staging Key", d."Payment Method Key", d."Valid From"
    from s join {{ ref('stg_payment_method') }} d
      on d."WWI Payment Method ID" = s."WWI Payment Method ID"
     and s."Last Modified When" > d."Valid From"
     and s."Last Modified When" <= d."Valid To"
),

picked as (
    select dim, sk, k
    from (
        select *, row_number() over (partition by dim, sk order by vf asc, k asc) as rn
        from cands
    )
    where rn = 1
)

select
    s."Transaction Staging Key",
    s."Date Key",
    cast(coalesce(cp.k, 0) as integer) as "Customer Key",
    cast(coalesce(bp.k, 0) as integer) as "Bill To Customer Key",
    cast(coalesce(sp.k, 0) as integer) as "Supplier Key",
    cast(coalesce(tp.k, 0) as integer) as "Transaction Type Key",
    cast(coalesce(pp.k, 0) as integer) as "Payment Method Key",
    s."WWI Customer Transaction ID",
    s."WWI Supplier Transaction ID",
    s."WWI Invoice ID",
    s."WWI Purchase Order ID",
    s."Supplier Invoice Number",
    s."Total Excluding Tax",
    s."Tax Amount",
    s."Total Including Tax",
    s."Outstanding Balance",
    s."Is Finalized",
    s."WWI Customer ID",
    s."WWI Bill To Customer ID",
    s."WWI Supplier ID",
    s."WWI Transaction Type ID",
    s."WWI Payment Method ID",
    s."Last Modified When"
from s
left join picked cp on cp.dim = 'cust' and cp.sk = s."Transaction Staging Key"
left join picked bp on bp.dim = 'bill' and bp.sk = s."Transaction Staging Key"
left join picked sp on sp.dim = 'supp' and sp.sk = s."Transaction Staging Key"
left join picked tp on tp.dim = 'tt'   and tp.sk = s."Transaction Staging Key"
left join picked pp on pp.dim = 'pm'   and pp.sk = s."Transaction Staging Key"
