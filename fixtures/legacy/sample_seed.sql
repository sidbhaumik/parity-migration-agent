/*
  Small hand-written sample dataset for the legacy fixture. Synthetic data only.
  Phase 3 replaces this with a generated seed family; this file exists so every procedure
  can be executed now, and so each planted trap has at least one row that triggers it.

  Written as plain multi-row INSERTs (no N'' literals, no GO) so the same file loads into
  SQL Server and DuckDB.

  Traps (see README.md for which procedure each one hits):
    T1 NULL join keys       orders.customer_id NULL (1005); order_lines.product_id NULL (line 12)
    T2 trailing spaces      region 'north ', 'West  '; category 'hardware '; sku 'sku-101 ';
                            status 'CANCELLED '
    T3 mixed-case strings   status 'Cancelled'/'CANCELLED '; region North/north/NORTH;
                            category Hardware/hardware/HARDWARE; dim name 'WIDGET' vs 'Widget'
    T4 rounding             customer 2 spends 112.05 over 2 orders: average 56.025 rounds to
                            56.03 in exact decimal, 56.02 if computed in floating point
    T5 integer division     order 1001: 5 units over 2 lines; order 1003: 7 over 2
    T9 ranking ties         Hardware: products 102 and 103 tie on units sold
    T6 ISNULL typing        orders.channel is VARCHAR(6); NULL channel on order 1004
    T7 NULL comparison      rpt.dim_product 103 has NULL category (MERGE change detection)
    T8 orphan key           order 1011 references customer 99, which does not exist
*/

INSERT INTO dbo.customers
    (customer_id, first_name, last_name, email, region, signup_date, is_active)
VALUES
    (1, 'Ada',     'Lovelace', ' Ada.Lovelace@Example.com ', 'North',  '2021-03-14', 1),
    (2, 'Grace',   'Hopper',   'grace@example.com',          'north ', '2020-07-01', 1),
    (3, 'Alan',    'Turing',   'ALAN@EXAMPLE.COM',           'NORTH',  '2022-11-30', 1),
    (4, 'Edsger',  NULL,       'edsger@example.com',         'South',  '2019-01-15', 1),
    (5, 'Barbara', 'Liskov',   NULL,                         'south',  '2023-05-05', 1),
    (6, 'Ken',     'Thompson', 'ken@example.com',            NULL,     '2021-09-09', 1),
    (7, 'Dennis',  'Ritchie',  'dennis@example.com',         'East',   '2018-12-31', 0),
    (8, 'Frances', 'Allen',    'frances@example.com',        'West  ', '2024-02-29', 1);

INSERT INTO dbo.products
    (product_id, sku, product_name, category, unit_price, is_discontinued)
VALUES
    (101, 'sku-101 ', 'Widget',    'Hardware',    10.00, 0),
    (102, 'SKU-102',  'Gadget',    'hardware ',   25.50, 0),
    (103, 'SKU-103',  'Gizmo',     'HARDWARE',     3.35, 0),
    (104, 'SKU-104',  'Doohickey', 'Hardware',     7.25, 0),
    (105, 'SKU-105',  'Cable',     'Electronics',  2.01, 0),
    (106, 'SKU-106',  'Charger',   'electronics', 15.00, 1),
    (107, 'SKU-107',  'Manual',    NULL,           1.00, 0),
    (108, 'sku-108',  'Sprocket',  'Garden',       4.99, 0);

INSERT INTO dbo.orders
    (order_id, customer_id, order_date, status, channel, shipping_fee)
VALUES
    (1001, 1,    '2024-01-05', 'shipped',    'web',   5.00),
    (1002, 1,    '2024-02-10', 'Cancelled',  'web',   5.00),
    (1003, 2,    '2024-01-20', 'delivered',  'store', NULL),
    (1004, 3,    '2024-03-03', 'shipped',    NULL,    7.50),
    (1005, NULL, '2024-03-15', 'shipped',    'phone', 0.00),
    (1006, 4,    '2024-04-01', 'CANCELLED ', 'web',   5.00),
    (1007, 5,    '2024-04-02', 'delivered',  'store', 2.50),
    (1008, 6,    '2024-04-03', 'shipped',    'web',   NULL),
    (1009, 7,    '2024-04-04', 'shipped',    'web',   5.00),
    (1010, 2,    '2024-05-01', 'pending',    'phone', NULL),
    (1011, 99,   '2024-05-02', 'shipped',    'web',   5.00);

INSERT INTO dbo.order_lines
    (order_line_id, order_id, product_id, quantity, unit_price, discount_pct)
VALUES
    (1,  1001, 101,   3, 10.00, NULL),
    (2,  1001, 105,   2,  2.01,  0.00),
    (3,  1002, 102,   1, 25.50, NULL),
    (4,  1003, 102,   4, 25.50, 10.00),
    (5,  1003, 103,   3,  3.35, NULL),
    (6,  1004, 101,  25, 10.00,  5.00),
    (7,  1005, 104,   2,  7.25, NULL),
    (8,  1006, 105,  10,  2.01, NULL),
    (9,  1007, 103,   3,  3.35, 12.50),
    (10, 1007, 104,   2,  7.25, NULL),
    (11, 1007, 107,   1,  1.00, NULL),
    (12, 1008, NULL,  1,  4.99, NULL),
    (13, 1008, 102,   2, 25.50, NULL),
    (14, 1009, 101,   5, 10.00, NULL),
    (15, 1011, 106,   1, 15.00, NULL);

INSERT INTO dbo.returns
    (return_id, order_line_id, return_date, quantity, refund_amount)
VALUES
    (1, 4,  '2024-02-01',  1, NULL),
    (2, 6,  '2024-03-20',  5, 45.00),
    (3, 9,  '2024-04-20',  3, 10.05),
    (4, 8,  '2024-04-10', 10, 20.10);

-- Pre-existing state of the MERGE target before usp_upsert_dim_product runs.
INSERT INTO rpt.dim_product
    (product_id, sku, product_name, category, list_price, is_current, last_action)
VALUES
    (101, 'SKU-101', 'WIDGET',    'Hardware',    10.00, 1, 'INSERT'),
    (102, 'SKU-102', 'Gadget',    'Hardware',    20.00, 1, 'INSERT'),
    (103, 'SKU-103', 'Gizmo',     NULL,           3.35, 1, 'INSERT'),
    (104, 'SKU-104', 'Doohickey', 'Hardware',     7.25, 1, 'INSERT'),
    (106, 'SKU-106', 'Charger',   'Electronics', 15.00, 1, 'INSERT'),
    (109, 'SKU-109', 'Old Thing', 'Garden',       9.99, 0, 'RETIRE');
