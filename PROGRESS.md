# Progress

## Status
Collector in production since 2026-11-16 on its own VM `tc-collector` (`ssh tc-vm`); family VM
`siwel-turn` off-limits. Daily archive on HF; P1 data gate met (TGV/IC 100 % labelled, 4 weeks).
Modelling (`src/tc/learn/`, docs/experiments/, review: 2026-12-14-four-week-review.md):
- train delays: LightGBM +2-3 % vs B0 (gate +10 % far) -> descriptive punctuality (ADR 0016);
- connections: same-day model reads SNCF alert text (ADR 0014, AUC 0.90-0.91 on unseen days);
  booking-time model recency-weighted, relative gate (ADR 0012); page Fiabilité (ADR 0013).
- **site (Cloudflare Worker `train-correspondances`, `site/`)**: RAPTOR (any number of changes,
  walks, IDF crossings from the IDFM GTFS, IDF-only stations; ADR 0008-0010); reliability per
  connection, plan B + time lost; live SNCF alerts; punctuality per ride; legal notice and
  privacy page `mentions`; Cloudflare Web Analytics on since 2026-12-11 (ADR 0015); page per
  train `/train?n=` + sitemap.xml (ADR 0017); .ics / Google Agenda (ADR 0018); design overhaul
  (ADR 0019, docs/DESIGN.md); search by city + « Où le trouver ? » train number guide (ADR 0020).
- nightly `nightly-model` (03:41 + 10:17 UTC, skips days without new data): monitor, retrain, 3 d
  timetables, punctuality, IDF crossings; push -> Cloudflare. pytest green (190).
## Next
1. Owner: usability tests over the holidays (docs/interviews/). Google Search Console verified and
   sitemap sent 12-14 (owner's account): check indexed train pages and queries from ~12-28.
2. Watch the Fiabilité page (holidays from 12-19). Weather D-2 (12-14): real effect, no held-out gain;
   redo Jan-Feb 2027. Strikes: alerts only. Later: holidays effect, monthly study (P4), IDFM RT.
## Open questions
- Collector memory 462/768 MB (watch); HF token scope; workers.dev shows e-mail prefix; legal
  page uses the LCEN anonymity option (owner may prefer a name).
