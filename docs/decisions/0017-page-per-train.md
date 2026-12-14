# 0017 — Page per train (P3), daily history, sitemap, line ids across timetables

Status: accepted (2026-12-14)

## Decision
`train.html?n=<number>` (served as `/train?n=...`; links in journey details, index and footer):
- the train's runs today and the next 2 days from the published timetables, each stop with its
  planned times and its punctuality (ADR 0016); today, live delays from the SNCF feed while the
  run is in its window, and SNCF alerts today and tomorrow (same code as the search page);
- how it ended each archived day: minutes late at its terminus, cancelled, or stopped before its
  terminus (`model/recent/<train mod 64>.json`, written nightly by `tc.learn.punctuality.recent`,
  one run per number and day, partial edge days left out; ~1.7 MB in 64 files of <= 31 KB);
- `sitemap.xml` (search page, monitoring page, one URL per train of the timetables or of the
  history, ~17 000) and `robots.txt`, for free acquisition through search engines (plan P4).

## Why one client-rendered page with a query string
The site is static assets only (no Worker code). Prerendering ~17 000 pages nightly would rewrite
tens of MB in git every night and approach the free plan's file limit. One page reading the same
shards as the search page costs nothing more; search engines render JavaScript.
`/train.html?n=` redirects to `/train?n=` with the query kept (checked 2026-12-14).

## Line ids renewed with the timetable
SNCF changed some line ids with the annual timetable of 2026-12-13: those trains lost their
history at the line and train levels and showed the brand average at every station (2.5 % of TER
stops). `align_lines` moves the history to the current ids (each running train takes its line,
the other trains of an old line follow the majority): train-level hits now equal the stops seen
(TER 94.0 % -> 96.5 %); held-out gain vs line 2.43 % -> 2.51 %.

## Not done
Per-day history at intermediate stations (the per-station shares cover it), prerendered HTML,
calendar export: ADR 0018.
