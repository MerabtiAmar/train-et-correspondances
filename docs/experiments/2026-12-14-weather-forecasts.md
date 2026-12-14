# Weather forecasts known at booking time (2026-12-14): real signal, not usable yet

Source: Open-Meteo Previous Runs API (free for non-commercial use, CC BY 4.0, no key): hourly
forecasts as issued 1 and 2 days before, for 296 cells of 0.5 degree holding SNCF stations, days
2026-11-16..12-16 (8 requests of 40 cells). Daily per cell: max gust, rain, snow, min/max
temperature. A run's exposure = max over the cells of its stops up to the stop considered.
Data: 28 archived days, arrival stops of the published plan (tc.learn.punctuality history).

## Signal
- Day level: share of stops >= 15 min late or cancelled vs share of runs with forecast gusts
  >= 70 km/h: r = +0.59; rain >= 15 mm: r = +0.54; snow +0.20; frost -0.18 (28 days).
- Same train, windy vs calm days (outcome at its last stop, D-2 forecast along the run):
  gusts >= 70 km/h 9.9 % -> 17.2 % (x1.74, 9 443 trains); >= 80 km/h x1.88; rain >= 15 mm x1.57.
  Windy days: 11-17..11-25 and 12-09..12-12.

## Held-out use
| method | 12-06..09 | 12-10..13 |
|---|---|---|
| LightGBM + history + weather vs without (>= 5 min, Brier) | +0.7 pt | -0.2 pt |
| punctuality x factor when gusts >= 70 or rain >= 15 (>= 15 min) | +0.10 % | -0.62 % |

The factor learnt on the training days (x1.5-1.7 for >= 15 min) over-corrects the December
episode (observed x1.18): the effect depends on the episode (storm strength, region, direction)
and 2-3 episodes cannot calibrate it. Not deployed.

## Next
Repeat with a full winter (January-February 2027): the API serves past forecasts retroactively,
so nothing needs archiving meanwhile. For commercial use the source would have to change
(Météo-France open data, Licence Ouverte), Open-Meteo's free tier being non-commercial.
Strikes: no structured source of announced strikes; SNCF alerts carry them 12-24 h ahead and are
already shown on journeys. School holidays: none in the archive yet (first from 2026-12-19).
