# Weather data: verified facts (2026-12-14)

- Open-Meteo Previous Runs API: `https://previous-runs-api.open-meteo.com/v1/forecast` with
  `hourly=<var>_previous_day1,<var>_previous_day2,...`, `start_date`, `end_date`,
  `timezone=Europe%2FParis`; several points per call (comma-separated latitude / longitude lists,
  40 per call worked). Past forecasts for Nov-Dec 2026 available. No key.
- Terms: free for non-commercial use (< 10 000 calls/day), data CC BY 4.0 (attribution
  "Weather data by Open-Meteo.com"); commercial use needs a paid plan, so a commercial version of
  this project would switch to Météo-France open data (Licence Ouverte).
- Results on 4 weeks: docs/experiments/2026-12-14-weather-forecasts.md (signal real, not usable).
