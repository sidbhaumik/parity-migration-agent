-- Integration.Transaction_Staging final state: every row with the five dimension keys updated.
select * from {{ ref('int_transaction_staging_keyed') }}
