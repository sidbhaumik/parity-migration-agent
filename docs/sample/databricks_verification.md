# Databricks verification

Re-verification of run `eval-20261212-0117-1` (prompt `6af0caf5caa1afc3`) on Databricks, catalog `workspace`, 19 seed sets, 535 s. Models were translated from DuckDB SQL with sqlglot; no model call.

**6 VERIFIED, 0 MISMATCH, 0 NEEDS_HUMAN, 1 NOT_PORTABLE.**

| Procedure | Status | Detail |
|---|---|---|
| dbo.usp\_load\_active\_customers | VERIFIED | 19/19 clean diffs |
| dbo.usp\_sales\_by\_region | VERIFIED | 19/19 clean diffs |
| dbo.usp\_order\_size\_bands | VERIFIED | 19/19 clean diffs |
| dbo.usp\_customer\_net\_value | VERIFIED | 19/19 clean diffs |
| dbo.usp\_top\_products\_by\_category | VERIFIED | 19/19 clean diffs |
| dbo.usp\_upsert\_dim\_product | VERIFIED | 19/19 clean diffs |
| dbo.usp\_compute\_loyalty\_points | NOT_PORTABLE | needs loyalty\_points |
| dbo.usp\_dynamic\_region\_report | skipped | NEEDS\_HUMAN on DuckDB |

## Models that could not be ported

| Model | Reason |
|---|---|
| marts/loyalty\_points.sql | type INT128 has no Databricks equivalent |

## Comparison rules

- row order ignored
- integers and decimals: exact value \(scale ignored, 1.0 = 1.00\)
- floats: rounded to 1e-09 before comparison
- strings: exact \(case- and trailing-space-sensitive\)
- datetimes: truncated to ms
- NULL equals NULL

Scratch schemas created: 3, left behind: 0.
