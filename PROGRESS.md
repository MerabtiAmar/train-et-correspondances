# Progress

## Status
Collector in production since 2026-11-16 on its own VM `tc-collector` (`ssh tc-vm`); family VM
`siwel-turn` off-limits. Daily archive on HF; all trains listed, labels are realised delays.
Modelling (`src/tc/learn/`, ADR 0006-0007, docs/experiments/2026-12-01-*.md):
- booking time: LightGBM +4-5 % Brier vs B0 (gate not reached); TabPFN-3 benchmark only (group `bench`);
- same-day connection risk: plan gate met at 60/30/15 min before (both folds);
- **live demo online (2026-12-01)**: Cloudflare Worker `train-correspondances` serves `site/`
  (wrangler.jsonc). The page reads the SNCF feed in the browser (CORS open), computes the same
  features as Python (site/app/core.mjs) and applies the compact model (site/model/connection.json,
  150 trees, 183 KB). Held-out 27-30 Nov: +58 / +42 / +26 % Brier vs margin rule at 1-15 / 16-30 /
  31-60 min before arrival, ECE 1.4-2.0 pt, AUC 0.93 / 0.85 / 0.74. Live smoke test OK.
- nightly GitHub Actions `nightly-model`: tests, retrain on the last 28 days from HF, push model ->
  Cloudflare redeploys. No secret needed. First scheduled run: 2026-12-02 03:15 UTC.
`uv run pytest -q`: 127 passed (incl. JS == Python parity via node); ruff clean.

## Next
1. Check the first nightly run (GitHub > Actions). Works / strikes features from alert text.
2. Demo limits: only trains in the next ~60 min are in the feed; add planned departures (static
   GTFS) so later connections show too. Waiting-list form on the site.
3. Phase 0 interviews (owner, docs/interviews/); 4-week data gate ~2026-12-14.

## Open questions
- Collector memory peak 462 MB / 768 MB: watch. Optional: HF token limited to the one dataset.
- The workers.dev address contains the owner's e-mail prefix (account subdomain can be renamed).
