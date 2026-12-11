# 0015 — Legal notice, privacy page and audience measure

Status: accepted (2026-12-11)

## Decision
- `site/mentions.html`, linked from every page: publisher (non-professional individual, identity
  not published as the LCEN allows; contact through the public repository's issues), host
  (Cloudflare, Inc.), independence and no-guarantee statements, data sources and licences (ODbL,
  Licence Mobilités), and what happens to visitor data: nothing collected by the publisher,
  searches computed in the browser, 4 recent trips in localStorage, live feeds fetched from
  transport.data.gouv.fr, Cloudflare hosting logs, audience measure.
- Audience measure: Cloudflare Web Analytics (free, no cookie or browser storage, aggregated
  counts). `site/app/analytics.mjs` adds the beacon only when `ANALYTICS_TOKEN` is set; the token
  is created by the owner in the Cloudflare dashboard (Web Analytics > Add a site) and is public by
  design (it sits in the page).

## Why
The plan (P3) requires the legal minimum before showing the site to the public, and usage numbers
decide later steps (IDFM real time, interviews). Cloudflare already hosts the site, so the measure
adds no new third party and costs nothing; self-hosted counters would need a server.
