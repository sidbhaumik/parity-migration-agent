/*
  Parity legacy fixture: synthetic retail schema (SQL Server 2022, T-SQL).
  All names and data are synthetic. Run inside an empty database; batches are separated by GO.

  dbo.*  source tables read by the procedures
  rpt.*  output tables written by the procedures

  No foreign keys on purpose: edge-case seed sets need orphan and NULL keys.
  Default collation (SQL_Latin1_General_CP1_CI_AS) is case-insensitive and ignores trailing
  spaces in comparisons; several procedures depend on that.
*/

CREATE TABLE dbo.customers (
    customer_id  INT           NOT NULL PRIMARY KEY,
    first_name   NVARCHAR(50)  NULL,
    last_name    NVARCHAR(50)  NULL,
    email        NVARCHAR(200) NULL,
    region       NVARCHAR(20)  NULL,
    signup_date  DATE          NOT NULL,
    is_active    BIT           NOT NULL
);

CREATE TABLE dbo.products (
    product_id       INT            NOT NULL PRIMARY KEY,
    sku              VARCHAR(20)    NOT NULL,
    product_name     NVARCHAR(100)  NOT NULL,
    category         NVARCHAR(50)   NULL,
    unit_price       DECIMAL(10, 2) NOT NULL,
    is_discontinued  BIT            NOT NULL
);

CREATE TABLE dbo.orders (
    order_id      INT            NOT NULL PRIMARY KEY,
    customer_id   INT            NULL,
    order_date    DATE           NOT NULL,
    status        VARCHAR(20)    NOT NULL,
    channel       VARCHAR(6)     NULL,
    shipping_fee  DECIMAL(10, 2) NULL
);

CREATE TABLE dbo.order_lines (
    order_line_id  INT            NOT NULL PRIMARY KEY,
    order_id       INT            NOT NULL,
    product_id     INT            NULL,
    quantity       INT            NOT NULL,
    unit_price     DECIMAL(10, 2) NOT NULL,
    discount_pct   DECIMAL(5, 2)  NULL
);

CREATE TABLE dbo.returns (
    return_id      INT            NOT NULL PRIMARY KEY,
    order_line_id  INT            NOT NULL,
    return_date    DATE           NOT NULL,
    quantity       INT            NOT NULL,
    refund_amount  DECIMAL(10, 2) NULL
);
GO

CREATE SCHEMA rpt;
GO

-- 01 usp_load_active_customers
CREATE TABLE rpt.active_customers (
    customer_id  INT           NOT NULL PRIMARY KEY,
    full_name    NVARCHAR(101) NULL,
    email        NVARCHAR(200) NULL,
    region       NVARCHAR(20)  NULL,
    signup_year  INT           NOT NULL
);

-- 02 usp_sales_by_region
CREATE TABLE rpt.sales_by_region (
    region          NVARCHAR(20)   NULL,
    order_count     INT            NOT NULL,
    customer_count  INT            NOT NULL,
    units_sold      INT            NOT NULL,
    gross_revenue   DECIMAL(12, 2) NOT NULL
);

-- 03 usp_order_size_bands
CREATE TABLE rpt.order_size_bands (
    order_id             INT            NOT NULL PRIMARY KEY,
    channel              VARCHAR(6)     NOT NULL,
    line_count           INT            NOT NULL,
    total_units          INT            NOT NULL,
    avg_units_per_line   INT            NOT NULL,
    shipping_fee         DECIMAL(10, 2) NOT NULL,
    size_band            VARCHAR(10)    NOT NULL
);

-- 04 usp_customer_net_value
CREATE TABLE rpt.customer_net_value (
    customer_id    INT            NOT NULL PRIMARY KEY,
    order_count    INT            NOT NULL,
    gross_amount   DECIMAL(12, 2) NOT NULL,
    refund_amount  DECIMAL(12, 2) NOT NULL,
    net_amount     DECIMAL(12, 2) NOT NULL,
    value_tier     VARCHAR(10)    NOT NULL
);

-- 05 usp_top_products_by_category
CREATE TABLE rpt.top_products_by_category (
    category          NVARCHAR(50)   NULL,
    product_id        INT            NOT NULL PRIMARY KEY,
    product_name      NVARCHAR(100)  NOT NULL,
    units_sold        INT            NOT NULL,
    revenue           DECIMAL(12, 2) NOT NULL,
    sales_rank        INT            NOT NULL,
    sales_dense_rank  INT            NOT NULL,
    row_num           INT            NOT NULL
);

-- 06 usp_upsert_dim_product (MERGE target; also has pre-existing rows from the seed)
CREATE TABLE rpt.dim_product (
    product_id    INT            NOT NULL PRIMARY KEY,
    sku           VARCHAR(20)    NOT NULL,
    product_name  NVARCHAR(100)  NOT NULL,
    category      NVARCHAR(50)   NULL,
    list_price    DECIMAL(10, 2) NOT NULL,
    is_current    BIT            NOT NULL,
    last_action   VARCHAR(10)    NOT NULL
);

-- 07 usp_compute_loyalty_points
CREATE TABLE rpt.loyalty_points (
    customer_id       INT            NOT NULL PRIMARY KEY,
    order_count       INT            NOT NULL,
    total_spend       DECIMAL(12, 2) NOT NULL,
    avg_order_amount  DECIMAL(12, 2) NOT NULL,
    points            INT            NOT NULL,
    tier              VARCHAR(10)    NOT NULL
);

-- 08 usp_dynamic_region_report
CREATE TABLE rpt.region_report (
    region         NVARCHAR(20)   NULL,
    customer_id    INT            NOT NULL,
    gross_revenue  DECIMAL(12, 2) NOT NULL
);
GO
