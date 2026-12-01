# 2026-12-01 — Same-day horizon and connection backtest

Same data and folds as `2026-12-01-first-model.md` (published plan only, rolling origin, two
4-day test windows). Event: "late >= 5 min or cancelled" at the target stop.

## Same-day horizon (`tc.learn.sameday`)
Question asked L minutes before the planned time of the target stop. Real-time facts used: only
stops of the same run already passed at that moment (planned + realised delay <= question time):
their delay, skipped stops so far, planned minutes left. Persistence = class frequencies per state
bucket of the train (not started, skipping, delay < 2, 2-5, 5-10, 10-20, >= 20 min).

| Question time | Running already | LightGBM vs B0 | AUC | ECE | Persistence vs B0 |
|---|---|---|---|---|---|
| booking | 0 % | +5.1 / +3.8 % | 0.671 / 0.694 | 5.4 / 2.9 pt | - |
| 60 min before | 23-25 % | +11.0 / +12.6 % | 0.698 / 0.729 | 4.9 / 3.6 pt | +10.5 / +7.3 % |
| 30 min before | 50-52 % | +27.2 / +30.9 % | 0.778 / 0.806 | 5.2 / 3.3 pt | +24.5 / +23.1 % |
| 15 min before | 70-71 % | +48.7 / +51.2 % | 0.871 / 0.888 | 4.0 / 2.9 pt | +40.4 / +39.7 % |

(fold 1 / fold 2). The Brier part of the plan gate (>= 10 % vs B0) is met from 60 min before; ECE is
3-5 pt, so a calibration step is still needed before publishing probabilities.

## Connections (`tc.learn.connections`)
Pairs: same station, train A arrives, train B leaves 5-30 min later (planned), trains only,
published plan only; held when nobody is cancelled and A's delay - B's delay <= gap - 3 min.

- 1 239 028 observed pairs (~103 k per day); 11.1 % would have been missed.
- Missed share by planned gap: 5-9 min 18.1 % (5.8 cancellation + 12.2 delay), 10-14 min 12.5 %
  (6.0 + 6.5), 15-19 min 9.6 % (5.8 + 3.9), 20-30 min 8.7 % (6.0 + 2.7).
  Beyond 10 min of margin, **cancellations cause most missed connections**.
- By arriving train, 5-9 min gap: TER 17.3 %, TGV INOUI 24.8 %; 20-30 min: TER 8.3 %, TGV 11.6 %,
  OUIGO 14.2 %.

Booking-time models of P(missed) on the test windows (Brier, lower is better):

| Model | Fold 1 | Fold 2 | AUC | ECE |
|---|---|---|---|---|
| constant | 0.0943 | 0.0870 | 0.50 | 2.0 pt |
| **gap only** (hold rate per planned gap) | **0.0929** | **0.0860** | 0.59 | 2.0 pt |
| independence of A and B (plan's first model) | 0.1018 | 0.0894 | 0.61-0.65 | 5-7 pt |
| LightGBM on pairs (gap, hour, categories, station, independence score) | 0.1021 | 0.0881 | 0.60-0.67 | 4-6 pt |

Nothing beats "gap only" yet. Independence over-estimates misses: in a disrupted network A and B
are late together, which saves many connections. History-based models rank better (higher AUC)
but are over-confident, because cancellations come in episodes (works, strikes, incidents) that
recent history does not predict and that end. Needed: works/strike information (alert text,
already planned), and the same-day connection model (A's current delay), which is the natural
next step given the same-day results above.

## Product reading
- Today we can honestly publish: miss rates per margin and train type (descriptive, plan's
  fallback), and same-day risk of a train being late at a stop, 15-60 min ahead.
- A booking-time connection probability is not better than the margin rule yet.
