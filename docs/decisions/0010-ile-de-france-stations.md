# 0010 — Start or end at any Île-de-France station

Status: accepted (2026-12-01)

## Decision
The 918 stations of the IDFM rail network that are not an SNCF station (metro, RER, Transilien,
tram: La Défense, Châtelet, Nation...) join the station search (`geo/idf-stations.json`, 20 KB
compressed, loaded at start). For each of them the nightly job computes hour-by-hour times to and
from the 15 main SNCF stations of Île-de-France (`geo/idf-access-YYYYMMDD.json`, ~200 KB
compressed, loaded only when such a station is searched):
- hub -> station: the forward scan already run for the crossings;
- station -> hub: one reverse connection scan (latest departure for arrivals every 5 min),
  vectorised over hubs, instead of 918 forward scans;
- 3 min between the street and the platforms; platforms within 500 m serve an SNCF station (was
  400 m: the line 4 at Montparnasse is 410 m from the station point).
On the site these times are added as station changes for the searched stations only (a copy of the
timetable), so the planner handles them like the Paris crossings: metro/RER alone to a hub,
metro/RER then train, train then metro/RER. Two Île-de-France-only stations: the site says it
plans train journeys and points to IDFM.

## Why
Only the searched stations' links are added: adding all 18 000 links to every search would slow
every RAPTOR round. The 15 hubs with >= 40 SNCF trains a day cover the Paris terminals, the TGV
stations (CDG 2, Marne-la-Vallée, Massy) and the main suburban ones.

## Limits
Planned times only, worst case of the hour; the line names come from an 11:00 trip (reversed for
station -> hub); nightly job +~3 min (both days).
