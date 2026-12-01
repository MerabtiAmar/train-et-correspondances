# 0009 — Île-de-France crossings from the IDFM timetables, hour by hour

Status: accepted (2026-12-01)

## Decision
The nightly job downloads the IDFM static GTFS (151 MB) and computes, for every pair of SNCF
stations of Île-de-France with a metro / RER / Transilien / tram platform within 400 m (36 today),
the time to go from one to the other, per hour of the day: a connection scan over all rail trips
of the day, vectorised over sources and departures every 10 min (~30 s per day on a laptop), worst
case kept per hour. The site uses these times as station changes (`site/app/plan.mjs`), replacing
the rough Paris rule (kept as a fallback when the file is missing); the connection risk applies to
the margin left after the crossing.

## Why
Shipping the whole IDF timetable to the browser would weigh ~4x the national one (490 000 stop
times a day) and slow the search on phones, for little gain: metro and RER run every few minutes.
A 45 KB table per day gives real line choices and times (Gare du Nord -> Gare de Lyon 28-33 min,
Montparnasse -> Gare de Lyon 36-39 min, Gare du Nord -> CDG 2 53-55 min).

## Limits
Planned times only (no IDF real time: needs a PRIM key; to revisit once the site is used).
Journeys may be a crossing alone (shown when faster than any train), start with one (leave
crossing time + 5 min before the train) or end with one; trains slower than the direct crossing
are dropped as detours. Journeys cannot start or end at an IDF-only station (step 2). Licence
Mobilités (not ODbL): attribution on the page, README and in each file; files keep that licence.
