# Progress

## Status
Collector in production since 2026-11-16 on its own VM `tc-collector` (`ssh tc-vm`); family VM
`siwel-turn` off-limits. Daily archive on HF; all trains listed, labels are realised delays.
Modelling (`src/tc/learn/`, ADR 0006-0007, docs/experiments/2026-12-01-*.md):
- booking time: LightGBM +4-5 % Brier vs B0 (gate not reached); TabPFN-3 benchmark only (group `bench`);
- same-day connection risk: plan gate met at 60/30/15 min before (both folds);
- **site (Cloudflare Worker `train-correspondances`, `site/`)**: From/To/When, timeline details, RAPTOR
  (any number of changes, short walks, Ile-de-France crossings by metro/RER/tram hour by hour from
  the IDFM GTFS, Licence Mobilités; ADR 0008-0009), next day in the evening; reliability per journey:
  live model within 60 min (core.mjs == Python, tested), else observed miss rate for that margin.
  Live model held-out: +58 / +42 / +26 % Brier vs margin rule at 1-15 / 16-30 / 31-60 min, ECE <= 2 pt.
- nightly GitHub Actions `nightly-model`: tests, retrain (last 28 days from HF), export model,
  today/tomorrow timetables, stations, miss rates, IDF crossings; push -> Cloudflare redeploys.
`uv run pytest -q`: all green (JS planner and parity tests via node); ruff clean.

## Next
1. Check the nightly run incl. the IDF step (GitHub > Actions); usability test with 3-5 people.
2. Step 2: start/end at any IDF station, end a journey by RER (e.g. Montparnasse -> CDG); IDF real
   time (PRIM key) once the site is used; user-set transfer time; works/strikes from alert text.
3. Phase 0 interviews (owner, docs/interviews/); 4-week data gate ~2026-12-14.

## Open questions
- Collector memory peak 462 MB / 768 MB (watch); HF token scope; workers.dev shows e-mail prefix.
