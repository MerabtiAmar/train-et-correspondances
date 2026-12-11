# Train punctuality per station, for direct journeys (2026-12-11)

Question: which estimate of "how does train X arrive at station S" is calibrated enough to show
travellers? Data: published-plan stops where one can arrive (origin excluded), 25 archived days
(2026-11-16 -> 12-10), 1.75 M stops. Train on the 28 days before a 4-day test window; classes
< 5, 5-15, 15-30, 30-60, >= 60 min, cancelled. ECE in points, 20 equal bins.

| estimate | fold | Brier (6 classes) | >= 15 min or cancelled: Brier / ECE | cancelled: ECE |
|---|---|---|---|---|
| B0 (brand > line > train > train x station), alpha 20 | 12-08..11 | 0.33453 | 0.07826 / 3.8 | 2.5 |
| via station (brand > line > line x station > train x station), alpha 20 | 12-08..11 | 0.32843 | 0.07624 / 2.1 | 1.3 |
| same, recency half-life 14 d (**chosen**) | 12-08..11 | 0.32856 | 0.07580 / 1.8 | 1.1 |
| B0, alpha 20 | 12-04..07 | 0.27440 | 0.05508 / 5.1 | 2.0 |
| via station, alpha 20 | 12-04..07 | 0.26418 | 0.05215 / 3.9 | 1.5 |
| same, half-life 14 d (**chosen**) | 12-04..07 | 0.26273 | 0.05143 / 3.5 | 1.4 |

- Shrinking a train's stop towards the same line at the same station beats shrinking towards the
  train's other stops (delays build up along the line): -1.8 % / -3.7 % multiclass Brier, half the
  calibration error on the 15-min event.
- Most of the remaining error is the day itself: 12-04..07 was a good period (5.3 % of stops 15 min
  late or more vs 9.2 % predicted). No estimate from past weeks can know that; the site says
  "ces 4 dernières semaines" and does not call it a forecast of the day.
- Half-life 7 d helps the good period and hurts the other; 14 d is the steady compromise.
- Exported nightly: 3.3 MB in 64 shards by train number (max 62 KB, ~12 KB compressed); the
  browser loads only the shards of the trains shown. Held-out scores in model/punctuality.json,
  shown on modeles.html.
