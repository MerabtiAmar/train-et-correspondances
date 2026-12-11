# 0012 — Recent days weigh more, gate relative to the rate table, daily monitoring

Status: accepted (2026-12-11). Amends the gate of ADR 0011.

## Context
From 2026-12-03 to 12-10 the booking-time model stayed off every night: its calibration error on
the 4 held-out days was 2.5-6 points, above the 2-point gate. The share of missed connections
moved from 9.5 % (late November) to 6.0 % (12-07) and back to 8.9 % (12-10); trained on 28 equal
days, both the model and the rate table shown instead were off by 2-4 points, so the gate fell
back on a table no better calibrated and less accurate (the model won on Brier 8 nights out of 9).

## Decision
- Recency weights (`tc.learn.recency`, half-life 7 days) in the booking-time model's trees,
  isotonic calibration and station/train/category rates, and in the rate table
  (`site_data.connection_rates`).
- Gate: published if Brier >= 0.5 % better than the rate table and ECE <= max(2 pt, table's
  ECE + 0.5 pt), never above 5 pt. (First run of the relative bound alone refused ECE 0.8 pt
  against a table at 0.3 pt on 12-11: both well calibrated.)
- `tc.learn.monitor`: before retraining, the nightly job scores the models published the night
  before on each day they never saw; history in `site/model/monitoring.json` (120 days), GitHub
  job summary, one line on the site ("Comment c'est calculé").
- Schedule at an unusual minute (03:41 UTC) plus a 10:17 UTC backup that exits when today's
  "Nightly model <date>" commit exists: runs had drifted from 04:26 to 18:24 UTC.

## Evidence
Replay of 10 nightly evaluations (data up to 12-01 ... 12-10, 4 held-out days each,
docs/experiments/2026-12-11-recency-backtest.md): Brier gain vs table +1.6 % -> +2.1 %, model
ECE 3.4 -> 2.3 pt, table ECE 3.0 -> 2.35 pt; published 2/10 nights (old gate, no weights) -> 7/10.
