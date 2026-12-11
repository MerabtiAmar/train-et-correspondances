# Progress

## Status
Collector in production since 2026-11-16 on its own VM `tc-collector` (`ssh tc-vm`); family VM
`siwel-turn` off-limits. Daily archive on HF; all trains listed, labels are realised delays.
Modelling (`src/tc/learn/`, ADR 0006-0007/0011, docs/experiments/):
- train delays at booking: LightGBM +4-5 % Brier vs B0 (gate not reached); TabPFN-3 bench only;
- connection risk: same-day model gate met (60/30/15 min); booking-time model (plan_model):
  recency-weighted (half-life 7 d), gate relative to the rate table (ADR 0012): replay of 10 nights
  +2.1 % Brier, ECE 2.3 pt, published 7/10 nights; monitoring page modeles.html (ADR 0013);
- **site (Cloudflare Worker `train-correspondances`, `site/`)**: From/To/When, timeline details, RAPTOR
  (any number of changes, short walks, Ile-de-France crossings by metro/RER/tram hour by hour from
  the IDFM GTFS, Licence Mobilités; start/end at any IDF station; ADR 0008-0010), next day in the
  evening; reliability: live model within 60 min, else booking-time model (or rate table);
  'si vous la ratez' per connection + time lost on average (risk x delay with plan B), background.
- nightly GitHub Actions `nightly-model` (03:41 UTC + 10:17 backup): monitor, retrain (28 days),
  timetables for 3 days, miss rates, IDF crossings; push -> Cloudflare. pytest all green, ruff clean.

## Next
1. Alerts (docs/experiments/2026-12-11-alerts.md): same-day only, cancellations x7 missed; show
   them on journeys, then same-day model features. ~12-14: 4-week review of the booking models.
2. Watch modeles.html (holidays from 12-19); usability tests and owner interviews (docs/interviews/).

## Open questions
- Collector memory peak 462 MB / 768 MB (watch); HF token scope; workers.dev shows e-mail prefix.
