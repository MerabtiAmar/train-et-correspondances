# Progress

## Status
Collector in production since 2026-11-16 on its own VM `tc-collector` (`ssh tc-vm`); family VM
`siwel-turn` off-limits. Daily archive on HF; all trains listed, labels are realised delays.
Modelling (`src/tc/learn/`, ADR 0006-0007/0011, docs/experiments/):
- train delays: LightGBM +4-5 % vs B0 (gate not reached) -> site shows descriptive punctuality per
  train and arrival station (4 weeks, shrunk via line x station, ADR 0016, ECE 1-2 pt held out);
- connection risk: same-day model (reads SNCF alert text, ADR 0014, Brier -11 %); booking-time
  model recency-weighted, relative gate (ADR 0012); monitoring page modeles.html (ADR 0013).
- **site (Cloudflare Worker `train-correspondances`, `site/`)**: RAPTOR (any number of changes,
  walks, IDF crossings from the IDFM GTFS, IDF-only stations; ADR 0008-0010); reliability per
  connection, plan B + time lost; live SNCF alerts; punctuality bar per ride; legal notice and
  privacy page `mentions.html`; Cloudflare Web Analytics wired but OFF (ADR 0015).
- nightly GitHub Actions `nightly-model` (03:41 UTC + 10:17 backup): monitor, retrain (28 days),
  timetables for 3 days, miss rates, punctuality, IDF crossings; push -> Cloudflare. pytest green.

## Next
1. Owner: create the site in Cloudflare Web Analytics, give the token -> `ANALYTICS_TOKEN` in
   site/app/analytics.mjs. Then usability tests over the holidays (docs/interviews/).
2. ~12-14: 4-week review of the booking models; watch modeles.html (holidays from 12-19).
3. Later: pages per train (SEO), .ics, IDFM real time once the site has users.

## Open questions
- Collector memory peak 462 MB / 768 MB (watch); HF token scope; workers.dev shows e-mail prefix.
- Legal page uses the LCEN anonymity option (publisher not named): owner may prefer a name.
