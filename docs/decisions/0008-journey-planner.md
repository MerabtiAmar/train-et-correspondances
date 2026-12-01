# 0008 — Journey planner: RAPTOR per first train, station changes by rule

Status: accepted (2026-12-01)

## Decision
`site/app/plan.mjs` plans journeys in the browser with RAPTOR rounds (up to 4 trains, i.e.
3 changes), run once per departure from the origin within 4 h of the requested time:
- a change needs >= 5 min of margin (as in training) and at most 4 h of waiting;
- the origin is never reached again (no loops through it);
- per first train, the option with the fewest changes arriving within 20 min of the earliest wins;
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

## Limits
Walking times are straight-line estimates; RER links to airports / Marne-la-Vallée are missing;
risks of station changes are taken from same-station connections with the same margin.
