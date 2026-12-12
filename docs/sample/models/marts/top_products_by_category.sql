with product_sales as (
    select
        p.category,
        p.product_id,
        p.product_name,
        sum(ol.quantity)                 as units_sold,
        sum(ol.quantity * ol.unit_price) as revenue
    from {{ ref('stg_order_lines') }} as ol
    inner join {{ ref('stg_orders') }} as o
        on o.order_id = ol.order_id
    inner join {{ ref('stg_products') }} as p
        on p.product_id = ol.product_id
    -- SQL Server default collation: case-insensitive, trailing spaces ignored
    where lower(rtrim(o.status)) <> 'cancelled'
    group by p.category, p.product_id, p.product_name
),

ranked as (
    select
        category,
        product_id,
        product_name,
        units_sold,
        revenue,
        rank() over (partition by lower(rtrim(category)) order by units_sold desc) as sales_rank,
        dense_rank() over (partition by lower(rtrim(category)) order by units_sold desc) as sales_dense_rank,
        row_number() over (partition by lower(rtrim(category)) order by units_sold desc, product_id) as row_num
    from product_sales
)

select
    category,
    cast(product_id as integer)        as product_id,
    product_name,
    cast(units_sold as integer)        as units_sold,
    cast(revenue as decimal(12, 2))    as revenue,
    cast(sales_rank as integer)        as sales_rank,
    cast(sales_dense_rank as integer)  as sales_dense_rank,
    cast(row_num as integer)           as row_num
from ranked
where sales_rank <= 3
