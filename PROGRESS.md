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
- nightly `nightly-model`: monitor, retrain, timetables, punctuality, IDF crossings -> Cloudflare.
## Next (goal since 12-17: present the project to SNCF for a junior data CDI)
1. Done 12-17: name + LinkedIn on site/README, README for recruiters, CI badges. **VM DOWN** since
   12-17 19:40 UTC (Oracle maintenance stop, restart refused "Out of host capacity"): owner retries
   with scripts/oci_start_vm.sh in Cloud Shell (DEPLOY §11). When up: check collector + upload.
2. Early January: SQL study of December missed connections (site + LinkedIn + reuse on
   transport.data.gouv.fr); then model report, project sheet, slides, demo video, interview prep.
3. Owner: interviews (docs/interviews/); Search Console from ~12-28. Watch Fiabilité (holidays).
## Open questions
- Collector memory 462/768 MB (watch); HF token scope; workers.dev shows e-mail prefix.
