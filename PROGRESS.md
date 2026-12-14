# Progress

## Status
Collector in production since 2026-11-16 on its own VM `tc-collector` (`ssh tc-vm`); family VM
`siwel-turn` off-limits. Daily archive on HF; P1 data gate met (TGV/IC 100 % labelled, 4 weeks).
Modelling (`src/tc/learn/`, docs/experiments/, review: 2026-12-14-four-week-review.md):
- train delays: LightGBM +2-3 % vs B0 (gate +10 % far) -> descriptive punctuality (ADR 0016);
- connections: same-day model reads SNCF alert text (ADR 0014, AUC 0.90-0.91 on unseen days);
  booking-time model recency-weighted, relative gate (ADR 0012), no weekday feature since 12-14;
  monitoring page modeles.html (ADR 0013).
- **site (Cloudflare Worker `train-correspondances`, `site/`)**: RAPTOR (any number of changes,
  walks, IDF crossings from the IDFM GTFS, IDF-only stations; ADR 0008-0010); reliability per
  connection, plan B + time lost; live SNCF alerts; punctuality bar per ride; legal notice and
  privacy page `mentions.html`; Cloudflare Web Analytics on since 2026-12-11 (ADR 0015); page per
  train `/train?n=` + sitemap.xml (ADR 0017); calendar export .ics / Google Agenda (ADR 0018).
- nightly `nightly-model` (03:41 + 10:17 UTC, skipped when no new archived day): monitor, retrain
  (28 d), timetables 3 d, punctuality + daily history, IDF crossings; push -> Cloudflare. pytest green.
## Next
1. Owner: usability tests over the holidays (docs/interviews/); Google Search Console: add the
   site (URL prefix), verify with an HTML file put in site/ (owner sends it), submit sitemap.xml.
2. Watch modeles.html (holidays from 12-19). Weather D-2 (12-14): real effect, no held-out gain;
   redo Jan-Feb 2027. Strikes: alerts only. Later: holidays effect, monthly study (P4), IDFM RT.
## Open questions
- Collector memory 462/768 MB (watch); HF token scope; workers.dev shows e-mail prefix; legal
  page uses the LCEN anonymity option (owner may prefer a name).
