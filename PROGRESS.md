# Progress

## Status
Collector in production since 2026-11-16 on its own VM `tc-collector` (`ssh tc-vm`); family VM
`siwel-turn` off-limits. 15 days on HF; all trains listed, labels are realised delays (docs/DATA.md).
Modelling (`src/tc/learn/`, ADR 0006, docs/experiments/2026-12-01-*.md), 2026-12-01:
- learning table 1.2 M rows (train run x stop), booking horizon = published plan (2 leaks removed);
- booking time: LightGBM +4-5 % Brier vs B0 (gate 10 % not reached); TabPFN-3 +5.7 % (benchmark only,
  non-commercial weights);
- same day: +11-13 % vs B0 at 60 min, +27-31 % at 30 min, +49-51 % at 15 min (AUC 0.87-0.89);
  ECE 3-5 pt, calibration still to add;
- connections: 1.24 M observed pairs, 11 % missed; beyond 10 min of margin most misses are
  cancellations; no booking-time model beats "hold rate per margin" yet.
- Phase 0 interview guide + grid: docs/interviews/ (owner runs the interviews).
`uv run pytest -q`: 119 passed; ruff clean. ML deps (polars, lightgbm, tabpfn) in dev group only.

## Next
1. Same-day connection model (A's current delay at question time) + calibration (isotonic).
2. Works / strikes features from alert text; cancellations drive most missed connections.
3. Booking model: explicit out-of-fold train history; re-run weekly; 4-week data gate ~2026-12-14.
4. Waiting-list page (owner: Cloudflare account); owner: interviews.

## Open questions
- Collector memory peak 462 MB / 768 MB: watch. Optional: HF token limited to the one dataset.
