# 0007 — Calibration: cross-fitted isotonic over day groups

Status: accepted (2026-12-01)

## Decision
Probabilities shown to users are calibrated with isotonic regression (numpy PAVA,
`tc.learn.calibration`), learnt on **out-of-fold** scores: the training days are dealt
round-robin into 3 groups, each group is scored by a model that never saw it, the isotonic map is
fitted on all those scores, and a final model trained on every day produces the predictions.
Implemented in `tc.learn.evaluate.fit_with_calibration` and `tc.learn.connections_sameday`.

## Why
A first version calibrated on the last training day only. It helped when that day looked like the
test days and hurt badly otherwise (fold 1 held out a Sunday, test was Monday-Thursday: ECE went
from 4.8 to 8.8 points). Out-of-fold scores mix weekdays and weekend days, and the map no longer
depends on one day. Result on same-day connections: ECE 1.4-2.5 points in every setting; on
same-day stops 15-30 min ahead: ECE 1.6-3.5 points (was 3.1-5.6).

## Limits
Calibration cannot fix a shift between weeks (overall disruption level). Booking-time and
60-min-ahead stop predictions stay at 4-8 points of ECE: they need more weeks of data and
disruption features (works, strikes, weather) rather than a better calibration map.
