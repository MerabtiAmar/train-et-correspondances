# Progress

## Status
Collector in production since 2026-11-16 on its own VM `tc-collector` (`ssh tc-vm`); family VM
`siwel-turn` off-limits. 15 days on HF; all trains listed, labels are realised delays (docs/DATA.md).
Modelling (`src/tc/learn/`, ADR 0006-0007, docs/experiments/2026-12-01-*.md), 2026-12-01:
- booking time: LightGBM +4-5 % Brier vs B0 (gate not reached); TabPFN-3 +5.7 % (benchmark only);
- same-day connection risk (A's and B's live state): +11-18 % / +28-38 % / +43-53 % vs "gap only"
  at 60 / 30 / 15 min before, ECE 1.4-2.5 pt: **plan gate met at every question time, both folds**;
- same-day stop delay: +29-32 % at 30 min, +49-52 % at 15 min, ECE 1.6-3.5 pt after calibration;
- calibration = cross-fitted isotonic over day groups (single-day version was unstable);
- connections: 11 % of 1.24 M observed pairs missed; beyond 10 min margin mostly cancellations.
- Phase 0 interview guide + grid: docs/interviews/ (owner runs the interviews).
- Site live 2026-12-01: Cloudflare Worker `train-correspondances` (static assets from `site/`,
  `wrangler.jsonc`), redeployed by Cloudflare on every push to main; placeholder page for now.
`uv run pytest -q`: 123 passed; ruff clean. ML deps (polars, lightgbm, tabpfn) in dev group only.

## Next
1. Serve it: nightly job (GitHub Actions) training the same-day connection model from HF data;
   a small live demo reading the GTFS-RT feed ("will I make my connection?").
2. Works / strikes features from alert text (cancellations drive misses at larger margins).
3. Re-run weekly; 4-week data gate ~2026-12-14. Waiting-list form on the site.

## Open questions
- Collector memory peak 462 MB / 768 MB: watch. Optional: HF token limited to the one dataset.
