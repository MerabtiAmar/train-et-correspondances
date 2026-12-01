# Progress

## Status
Collector in production since 2026-11-16 on its own VM `tc-collector` (`ssh tc-vm`); family VM
`siwel-turn` off-limits. 15 days on HF; all trains listed, labels are realised delays (docs/DATA.md).
2026-12-01, Phase 1-2 started (`src/tc/learn/`, ADR 0006, docs/experiments/2026-12-01-first-model.md):
- learning table: 1.2 M rows (train run x stop), 6 classes; booking horizon keeps the published plan
  (1.13 M rows, 27 k trips). Two leaks found and removed (ADDED trips, short trip ids).
- LightGBM vs B0 (rolling origin, 2 folds): +5.2 % / +3.9 % Brier, AUC 0.67-0.69, ECE 5.3 / 2.9 pt.
  Gate (>= 10 % vs B0, ECE <= 3) not reached yet; real but modest signal.
- TabPFN-3 (5 000 rows, CPU): +5.7 % vs B0, ECE 1.9, beats LightGBM (bootstrap CI > 0); weights are
  non-commercial and slow on CPU: benchmark only. TabPFN token already on the PC (since 2026-08).
`uv run pytest -q`: all green; ruff clean. ML deps (polars, lightgbm, tabpfn, torch) in dev group only.
Run: `uv run python -m tc.learn.evaluate --data <dir> --download --repo <user/dataset>`.

## Next
1. LightGBM + explicit train-history features (out-of-fold) + calibration on a held-out day.
2. Weather, holidays, strikes/works (alert text) features; re-run weekly as history grows.
3. Phase 0 still open: interview guide, waiting-list page (owner: interviews, Cloudflare account).

## Open questions
- Collector memory peak 462 MB / 768 MB: watch.
- Optional hardening: HF token limited to the one dataset.
