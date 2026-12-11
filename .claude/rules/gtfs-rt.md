---
paths:
  - "src/tc/ingest/**"
  - "src/tc/store/**"
  - "tests/**"
  - "scripts/**"
---

# SNCF feeds: verified facts (November 2026, transport.data.gouv.fr)

## URLs
- Trip Updates (GTFS-RT): `https://proxy.transport.data.gouv.fr/resource/sncf-gtfs-rt-trip-updates`. The former fallback `.../sncf-all-gtfs-rt-trip-updates` answers HTTP 404 (checked 2026-11-17), so `TRIP_UPDATES_URL_FALLBACK` is empty by default; the fallback mechanism stays for a future second source.
- Observed on the first night (2026-11-17, 00:44 Paris): one single empty cycle of the primary feed. Cause not verified.
- Service Alerts (GTFS-RT): `https://proxy.transport.data.gouv.fr/resource/sncf-gtfs-rt-service-alerts`
- Static GTFS (TGV, Intercités, TER), about 4-5 MB zip: `https://eu.ftp.opendatasoft.com/sncf/plandata/Export_OpenData_SNCF_GTFS_NewTripId.zip`
- Spare real-time source, not used yet: `https://proxy.transport.data.gouv.fr/resource/sncf-siri-lite-estimated-timetable`
- All URLs configurable via env vars.

## Behaviour
- Trip Updates refresh every 2 minutes and only cover trains running in the next 60 minutes. A train's final delay at a stop = the last estimate seen before it passes that stop. Poll every 120 s; one request per feed per cycle; User-Agent with project name and contact e-mail from env.
- One snapshot weighs about 1 MB: reduce at source, never store every snapshot.
- The feed has been empty for days at a time (2025 incidents). An empty or stale feed is a normal state: log it, count it, keep polling.

## Verified on 15 days of collected data (2026-11-16 to 11-30, audit of 2026-12-01)
- The Trip Updates feed lists **every running train, not only disrupted ones**: 80 % of stop rows have a delay of exactly 0 s, and 98 % of trains scheduled in the static GTFS on a weekday appear (TGV INOUI, OUIGO, Intercités, Lyria, ICE: 100 %; TER trains 99.5 %; TER buses 52-92 %; on-demand buses and tram-trains partial).
- Stops stay in the feed after the train has passed them (82 % last seen > 10 min after the predicted passage): the last kept value is the realised delay. Only 0.3 % of stops disappear > 30 min before passage.
- ~300-500 trains/day are CANCELED on weekdays; ~3 600 SKIPPED stops/day. About 15 % of feed trip_ids are absent from the static GTFS (E003); their planned time is `arrival_time - arrival_delay`.
- Alerts: cause is OTHER_CAUSE in 89 % and effect is always UNKNOWN_EFFECT: useless. The French header text is always present and every alert names a trip: use the text (NLP).
- Alerts (checked 2026-12-11 on 25 days): entity trip ids are short (`OCESN13151F` = train 13151), link by train number + date; the header is often generic ("Plus d'information :"), the HTML description carries the content; no alert is first seen >= 24 h before its train leaves its origin (same-day information only); the feed is ~690 KB with `access-control-allow-origin: *`.
- Some stop_ids are `StopArea:OCE<UIC>` instead of `StopPoint:...`; the train category is the text between `StopPoint:OCE` and `-<UIC>` (e.g. `TGV INOUI`, `Train TER`, `Car TER`, `INTERCITES`, `OUIGO`).

## Known data defects (national validator)
- trip_ids missing from the static GTFS (E003). Real ids look like `OCESN877703F4849586:2025-07-10T23:16:05Z`: they embed a timestamp, and apparently the commercial train number after `OCESN`. Verify on real data before relying on that.
- stop_ids missing from stops.txt (E011). Stop ids look like `StopPoint:OCETGV INOUI-87391003`: the last 8 digits are the UIC station code. Use the UIC code as the stable station key.
- stop_time_updates not sorted (E002), duplicate stop_sequence (E036), same stop twice in a trip (E009).
- Rule: never crash on these. Keep the row, flag it, count it in the daily coverage report.
- Service Alerts use the commercial train number as the common identifier across feeds (documented by SNCF).

## Storage conventions
- Timestamps stored in UTC. Keep `start_date` (service date) as given by the feed.
- Reduced key: (start_date, trip_id, stop_id, stop_sequence); latest feed timestamp wins.
- Partitions: `data/reduced/date=YYYY-MM-DD/`. Writes are atomic (temp file + rename).
