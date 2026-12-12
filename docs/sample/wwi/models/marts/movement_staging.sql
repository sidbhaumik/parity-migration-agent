-- Integration.Movement_Staging final state: every staged row with the dimension keys set by the UPDATE.
select * from {{ ref('int_movement_staging_keyed') }}
