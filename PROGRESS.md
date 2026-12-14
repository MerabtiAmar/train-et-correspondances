# Progress

## Status
Collector in production since 2026-11-16 on its own VM `tc-collector` (`ssh tc-vm`); family VM
`siwel-turn` off-limits. Daily archive on HF; all trains listed, labels are realised delays.
Modelling (`src/tc/learn/`, ADR 0006-0007/0011, docs/experiments/):
- train delays: LightGBM +2-3 % vs B0 on 4 weeks (gate +10 % far) -> site shows descriptive
  punctuality per train and arrival station (ADR 0016, ECE 1-2 pt held out);
- connection risk: same-day model (reads SNCF alert text, ADR 0014; AUC 0.90-0.91 on unseen days);
  booking-time model recency-weighted, relative gate (ADR 0012), no weekday feature since 12-14
  (4-week review, docs/experiments/2026-12-14-four-week-review.md); monitoring modeles.html.
- **site (Cloudflare Worker `train-correspondances`, `site/`)**: RAPTOR (any number of changes,
  walks, IDF crossings from the IDFM GTFS, IDF-only stations; ADR 0008-0010); reliability per
  connection, plan B + time lost; live SNCF alerts; punctuality bar per ride; legal notice and
  privacy page `mentions.html`; Cloudflare Web Analytics on since 2026-12-11 (ADR 0015).
- nightly `nightly-model` (03:41 + 10:17 UTC, skipped when no new archived day): monitor, retrain
  (28 d), timetables 3 d, punctuality, IDF crossings; push -> Cloudflare. pytest green.

## Next
1. Usability tests over the holidays (docs/interviews/); visits in the owner's Cloudflare
   dashboard (Web Analytics), token in site/app/analytics.mjs.
2. Watch modeles.html (holidays from 12-19). 4-week review done: P1 data gate met; train-delay
   model stays descriptive; next lever = info known at booking (weather, strikes, holidays).
3. Later: pages per train (SEO), .ics, IDFM real time once the site has users.

## Open questions
- Collector memory 462/768 MB (watch); HF token scope; workers.dev shows e-mail prefix; legal
  page uses the LCEN anonymity option (owner may prefer a name).
