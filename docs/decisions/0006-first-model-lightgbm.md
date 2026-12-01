# 0006 — First model: LightGBM multiclass, judged against B0; TabPFN as a benchmark only

Status: accepted (2026-12-01)

## Decision
- Target (docs/PLAN.md): 6 classes per (train run, stop): delay < 5, 5-15, 15-30, 30-60, >= 60 min,
  cancelled (trip CANCELED or stop SKIPPED). Built by `tc.learn.table` from the published archive.
- Booking horizon only: features known when buying a ticket (train number, line, brand, origin,
  destination, station, train category, planned hour and weekday, position in the run, run length).
  Trips ADDED in real time are excluded: they are not in the published plan.
- Model: **LightGBM** multiclass. Tabular data, high-cardinality categories handled natively (train
  number ~30 k values, station ~3 k), missing values, minutes of CPU on a laptop, free (MIT).
- Judged against two baselines: constant class frequencies, and **B0** = train history shrunk to
  line, brand and global (Dirichlet, alpha = 20). Rolling origin: train on all earlier days, test
  on the next 4 days, two folds. Metrics: 6-class Brier and log loss; for "late >= 5 or cancelled":
  Brier, ECE, AUC. Plan gate: Brier >= 10 % better than B0 and ECE <= 3 points.
- `polars` and `lightgbm` live in the **dev** group only: the collector image stays unchanged.

## TabPFN (owner request)
Checked on 2026-12-01 in the official README: TabPFN-3 / 3.5 exist, but their **weights are under a
non-commercial licence** (TabPFN-2 is Apache 2.0 + attribution), need a Prior Labs login to download,
and on CPU are limited to 5 000 training rows. So TabPFN is benchmarked (`tc.learn.tabpfn_bench`)
but cannot ship in a paid product without a commercial licence, which the 0 € budget excludes.

First results (docs/experiments/2026-12-01-first-model.md): LightGBM +3.9 to +5.2 % Brier vs B0,
gate not reached yet with 1-1.5 weeks of history. TabPFN-3 on 5 000 rows did better (+5.7 % vs B0,
ECE 1.9 pt, beats LightGBM by 0.0037 Brier, bootstrap CI excluding 0): kept as a reference ceiling,
not shipped (licence, CPU time). Explicit train-history features close most of the gap for LightGBM.

## Revisit if
More data shows a clear gap between LightGBM and a foundation model, or a commercially usable
tabular foundation model appears. Next steps either way: calibration on a held-out day
(isotonic or temperature), weather / holidays / strike features, and the connection model.
