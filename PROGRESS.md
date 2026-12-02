# Progress

## Status
Collector in production since 2026-11-16 on its own VM `tc-collector` (`ssh tc-vm`); family VM
`siwel-turn` off-limits. Daily archive on HF; all trains listed, labels are realised delays.
Modelling (`src/tc/learn/`, ADR 0006-0007/0011, docs/experiments/):
- train delays at booking: LightGBM +4-5 % Brier vs B0 (gate not reached); TabPFN-3 bench only;
- connection risk: same-day model gate met (60/30/15 min); booking-time model (plan_model) +2.4 %
  Brier vs rate table, ECE 1.1 pt, AUC 0.655 on 4 held-out days, published nightly behind a gate;
- **site (Cloudflare Worker `train-correspondances`, `site/`)**: From/To/When, timeline details, RAPTOR
  (any number of changes, short walks, Ile-de-France crossings by metro/RER/tram hour by hour from
  the IDFM GTFS, Licence Mobilités; start/end at any IDF station; ADR 0008-0010), next day in the
  evening; reliability: live model within 60 min, else booking-time model (or rate table);
  'si vous la ratez' per connection + time lost on average (risk x delay with plan B), background.
- nightly GitHub Actions `nightly-model`: tests, retrain (last 28 days from HF), export model,
  timetables for 3 days, stations, miss rates, IDF crossings; push -> Cloudflare redeploys.
`uv run pytest -q`: all green (JS planner and parity tests via node); ruff clean.

## Next
1. Check the nightly run incl. the IDF step (GitHub > Actions); usability test with 3-5 people.
2. ~2026-12-14: review both booking-time models on 4 weeks; add works/strikes from alert text.
3. Owner interviews (docs/interviews/); later IDF real time (PRIM key) once the site is used.

## Open questions
- Collector memory peak 462 MB / 768 MB (watch); HF token scope; workers.dev shows e-mail prefix.
