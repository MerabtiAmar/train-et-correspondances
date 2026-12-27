# Progress

## Status
Collector since 2026-11-16. Daily archive on HF; P1 data gate met (TGV/IC 100 % labelled, 4 weeks).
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
- nightly `nightly-model`: retrain, timetables, punctuality -> Cloudflare; no new data on HF since 12-16.
## Next (goal since 12-17: present the project to SNCF for a junior data CDI)
1. **tc-collector DOWN** since 12-17 (no capacity); its disk holds the only copy of 12-17: never
   terminate it. Stopgap on GitHub since 12-19 (ADR 0021; 89 % of polls, chained since 12-27).
   Owner 12-27: `siwel-turn` is no longer used, move the collector there. Waiting for SSH access
   (alias `siwel-vm`), then: stop its services, deploy, load the saved days, upload to HF.
2. Early January: SQL study of December missed connections (site + LinkedIn + reuse on
   transport.data.gouv.fr); then model report, project sheet, slides, demo video, interview prep.
3. Owner: interviews (docs/interviews/); Search Console from ~12-28. Watch Fiabilité (holidays).
## Open questions
- Collector memory 462/768 MB (watch); HF token scope; workers.dev shows e-mail prefix.
