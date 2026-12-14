# Four-week review (2026-12-14): 28 archived days, 2026-11-16 -> 12-13

## Data gate (plan P1: >= 90 % of planned TGV/IC runs labelled over 4 weeks): met
Planned runs of each day's published plan (that day's static snapshot) with a realised outcome,
27 days: TGV INOUI 100 %, OUIGO 99.9 %, Intercités 99.9 %, Lyria 100 %, ICE 100 %, TER 99.5 %;
partial as known: TER coaches 52.7 %, tram-trains 74.2 %.

## Same-day connection model with SNCF alerts (ADR 0014): confirmed on unseen days
Daily check (published model, day it never saw): AUC 0.81-0.85 from 12-01 to 12-10, then with
the alert features 0.896 (12-11), 0.902 (12-12), 0.911 (12-13); ECE 0.9-1.6 pt.

## Booking-time connection model: drop the weekday feature
Daily checks 12-02..12-12: better than the rate table on every weekday (+1.1 to +5.6 % Brier),
worse on weekends (-0.8 to -6.9 %), predicting 10.5-13 % missed vs 4.9-6.5 % observed. Miss rate
per day is dominated by the day itself (weekends: 5.8, 12.5, 15.4, 12.7, 6.4, 6.5, 4.9, 6.5 %):
with 4 weekends the trees learnt the bad weekend of 11-28/29 as a weekend effect.
Replay of 10 nights (train on the 28 days before D, test D, 2026-12-04..13):

| variant | pooled Brier vs rate table | weekdays | weekends | mean ECE | nights better than table |
|---|---|---|---|---|---|
| current (weekday 1-7) | +2.0 % | +3.4 % | -4.5 % | 2.88 pt | 7/10 |
| **no weekday (adopted)** | **+3.2 %** | +3.1 % | **+3.5 %** | **2.32 pt** | **10/10** |
| weekend flag only | +1.8 % | +3.3 % | -5.2 % | 2.95 pt | 7/10 |

Revisit a day-type feature once several months (holidays, many weekends) are archived.

## Train delays at booking time: no model beyond the published punctuality
Rolling origin, arrival stops of the published plan, event ">= 5 min late or cancelled":

| model | 12-06..09 vs B0 | ECE | 12-10..13 vs B0 | ECE |
|---|---|---|---|---|
| B0 (train history) | ref. | 5.2 pt | ref. | 4.1 pt |
| punctuality on the site (ADR 0016) | +3.1 % | 3.0 pt | +2.0 % | 1.7 pt |
| LightGBM (timetable features) | +2.4 % | 3.8 pt | +2.4 % | 2.0 pt |
| LightGBM + punctuality as features | +3.5 % | 2.7 pt | +2.9 % | 1.5 pt |
| (isotonic on the last training day) | worse in 3 of 4 | | | |

Early stopping keeps 9-13 trees: past the train's history, timetable features say little; what
decides a day (weather, incidents, strikes) is not in them. Plan gate (+10 % vs B0) far off; the
best model adds ~1 point over the descriptive punctuality, not worth a second model in the
browser. Next lever is new information known at booking: weather forecasts, announced strikes
(préavis), works calendars, school holidays (plan P1 enrichment).

## Operations
GitHub started the backup slot of 12-13 at 01:54 UTC on 12-14, before that day's upload; the
date-based skip then blocked the real run and the models stayed a day behind. The skip now
compares the newest archived day with the one the last retrain used (scripts/nightly_fresh.py).
