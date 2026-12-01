# 0008 — Journey planner: RAPTOR per first train, station changes by rule

Status: accepted (2026-12-01)

## Decision
`site/app/plan.mjs` plans journeys in the browser with RAPTOR rounds (up to 8 trains, a safety
net: see below), run once per departure from the origin within 4 h of the requested time:
- a change needs >= 5 min of margin (as in training) and at most 4 h of waiting;
- the origin is never reached again (no loops through it);
- per first train, the option with the lowest arrival + 20 min per change wins (fewer changes
  on ties);
  then journeys beaten on departure, arrival and number of changes at once are dropped, and so are
  journeys longer than 1.5 x the fastest + 1 h;
- changing station: on foot when two stations are < 700 m apart (8 min + 12 min/km), by metro
  between Paris terminals (25 min + 4 min/km). The connection risk uses the margin left after
  that time. No walking at the start or the end of a journey;
- evening searches (after 16:00) add the next day's timetable shifted by 24 h.

## Why
Running RAPTOR per first train gives one clear option per departure, which is what the page lists,
and stays fast without route grouping (10-130 ms on the real timetable, node). Without Paris
crossings most long trips (Brittany -> Alps, Lille -> Perpignan, Strasbourg -> Basque coast) came
out as 12-15 h detours. Transfer times between stations are rough estimates, not measured.

## Number of changes (measured 2026-12-01, timetable of 2026-12-02, departures after 07:00)
300 random pairs of stations with >= 2 trains a day: a journey is found for 255 with up to
4 trains, 280 with 6, 280 with 8 or 10; median 6 -> 15 ms, p95 29 -> 59 ms (node). Among
150 small-station pairs, 6 trains arrive earlier than 4 in 37 cases (median gain 97 min). A
cap of 3 changes hid real journeys, so the cap is only a safety net and the 20-min cost per
change keeps simple journeys first.

## Limits
Walking times are straight-line estimates; RER links to airports / Marne-la-Vallée are missing;
risks of station changes are taken from same-station connections with the same margin.
