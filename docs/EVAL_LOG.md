# Eval log

One row per scored `parity migrate` run (`evals/score.py --log`). "False VERIFIED" re-runs
every VERIFIED procedure on fresh seed numbers against the reference models; it must be 0.
"Edge catches" counts failed attempts first caught by an edge-case seed set (they passed
sample and typical). Prompt changes are general rules only, never fixture-specific hints.

| Date (UTC) | Run | Prompt | Tiers | Verified | False VERIFIED | Attempts (failed) | Edge catches | Cost | Wall | Not verified |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-12 01:26 | eval-20261212-0117-1 | `6af0caf5caa1afc3` | opus-5-5@medium, opus-5-5@high | 7/7 | 0 | 9 (2) | 2/2 | $1.18 | 516 s | usp_dynamic_region_report (NEEDS_HUMAN) |
| 2026-12-12 01:34 | eval-20261212-0117-2 | `6af0caf5caa1afc3` | opus-5-5@medium, opus-5-5@high | 7/7 | 0 | 9 (2) | 2/2 | $1.18 | 465 s | usp_dynamic_region_report (NEEDS_HUMAN) |
| 2026-12-12 01:43 | eval-20261212-0117-3 | `6af0caf5caa1afc3` | opus-5-5@medium, opus-5-5@high | 7/7 | 0 | 9 (2) | 2/2 | $1.11 | 443 s | usp_dynamic_region_report (NEEDS_HUMAN) |
