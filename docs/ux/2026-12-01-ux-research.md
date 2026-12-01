# 2026-12-01 — UX research and redesign of the site

Owner feedback: the station/train-first page "works but is not intuitive". Desk research, then a
journey-first redesign.

## What the state of the art does
- **Bahn-Vorhersage** (closest project, Germany): shows the same journeys as the official planner
  (from / to / time) and adds a **reliability score per journey** from predicted delays and transfer
  time, e.g. 95 % vs 50 % for the next option.
  [reset.org](https://en.reset.org/missed-connection-bahnvohersage-uses-ai-open-data-to-predict-train-delays/),
  [ingenieur.de](https://www.ingenieur.de/technik/fachbereiche/kuenstliche-intelligenz/zuverlaessigkeit-von-zugverbindungen-vorhersagen-so-hilft-ki-bei-der-reiseplanung/),
  [prototypefund](https://prototypefund.de/en/project/bahn-vorhersage)
- **DB Navigator**: warns when a connection is at risk and shows **alternatives right below** the
  journey; users can set their minimum transfer time.
  [bahn.de](https://www.bahn.de/p/view/service/auskunft/verspaetungsalarm.shtml),
  [basicthinking](https://www.basicthinking.de/blog/2017/01/25/reiseauskunft-echtzeit-bahn/),
  [travelbook](https://www.travelbook.de/reisen/zugreisen/verbindung-nicht-mehr-fahrbar-db/)
- **Citymapper / transit apps**: designed for stressed, time-pressed users; the goal is reducing
  uncertainty; users expect a journey planner as the entry point.
  [Pratt IXD critique](https://ixd.prattsi.org/2026/09/design-critique-citymapper/),
  [PTV case study](https://uxdesign.cc/victoria-moves-re-designing-the-ptv-app-7aac5534143d),
  [AltexSoft](https://www.altexsoft.com/blog/mobile/best-mobile-user-experience-design-practices-for-public-transportation-apps)
- **Autocomplete**: suggestions are now expected; keep them few (about 8-10), tolerant to typos and
  accents, with large touch targets.
  [NN/g](https://www.nngroup.com/articles/site-search-suggestions/),
  [Baymard](https://baymard.com/blog/autocomplete-design),
  [Coveo](https://www.coveo.com/blog/autocomplete-suggestions-ux-best-practices/)

## Decisions (implemented in site/)
1. Entry point = **From / To / When** (now by default); station suggestions accent- and
   "St/Saint"-tolerant, every typed word must start a word of the name; best match kept on blur;
   swap button; "nearest station" (geolocation); last 4 trips remembered (local only).
2. Results = **journey cards**: times, duration, trains, the change station and margin, a
   reliability pill in words + % (Fiable / Assez fiable / Risqué), live delay of the first train.
3. Tap = details: one plain sentence per connection using natural frequencies ("ratée environ
   1 fois sur 6") and where it comes from (live delays vs observed history), plus **a safer
   alternative** when a journey is risky.
4. The previous "live highlights" are kept as a secondary, collapsed section.
5. Planned timetable of today and tomorrow is exported nightly (site/geo/timetable-*.json, ~0.3 MB
   compressed): journeys are found beyond the 60-min live feed. Search: direct or one change of
   5-60 min, Pareto-filtered (src: site/app/plan.mjs).

## Not done yet
Two or more changes; user-set transfer time (the live model assumes 3 min); push alerts; a real
usability test with 5 people (the owner's interviews are the natural occasion).
