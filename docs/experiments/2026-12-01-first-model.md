# 2026-12-01 — First learning table and first booking-horizon models

Data: 15 collection days (2026-11-16 -> 11-30) from the public HF archive, 16 service days.
Code: `tc.learn.table` (table), `tc.learn.evaluate` (rolling origin), `tc.learn.tabpfn_bench`.
Decision record: ADR 0006.

## Learning table
- 1 206 839 rows (train run x stop), 31 805 trips; 0 row without planned time or outcome.
- Booking horizon keeps the published plan only: 77 069 rows excluded (ADDED trips, and short ids
  whose format alone reveals the outcome: 92-96 % of them end late or cancelled).
- Kept: 1 129 770 rows, 27 079 trips. Classes: < 5 min 78.4 %, 5-15 12.4 %, 15-30 3.4 %,
  30-60 1.9 %, >= 60 0.9 %, cancelled 3.1 %.

## Rolling origin (event "late >= 5 min or cancelled"; Brier lower is better)

| Test window | Train rows | Base rate | Constant | B0 | LightGBM | LightGBM vs B0 | AUC | ECE |
|---|---|---|---|---|---|---|---|---|
| 11-23 -> 11-26 | 474 k | 20.6 % | 0.1645 | 0.1671 | 0.1584 | +5.2 % | 0.671 | 5.3 pt |
| 11-27 -> 11-30 | 843 k | 18.8 % | 0.1541 | 0.1477 | 0.1419 | +3.9 % | 0.693 | 2.9 pt |

- Plan gate (>= 10 % better than B0 and ECE <= 3 pt): **not reached yet**.
- Signal is real but modest: risk ranking well above chance (AUC 0.67-0.69). In the last fold, stops
  the model rates at 65-75 % risk are late or cancelled 55-65 % of the time, vs 19 % on average.
- LightGBM is over-confident in the middle of the range (predicted 45 % -> observed 31-35 %):
  calibration on a held-out day is the obvious next fix.
- Most useful features: train number (~60 % of gain), line (~17 %), position in the run, station,
  weekday. Gains per brand vs B0: TER +3-4 %, TGV INOUI +4-5 %, Intercités +7-9 %, OUIGO +6-7 %.

## Two leaks found and removed (kept here as a warning)
1. ADDED trips (absent from the published plan) and the `is_added` flag: unknown at booking time.
2. Short trip ids (`OCESN862508F`): created when a trip is modified; 92-96 % late or cancelled.
   With them the score looked like +8 to +9 % vs B0; honestly it is +4 to +5 %.

## TabPFN-3 (owner request)
`tc.learn.tabpfn_bench`, last fold, the same 5 000 random test rows for every model. TabPFN-3 on CPU
(no GPU on the dev PC) is capped at 5 000 training rows, so it gets a random sample of the last 3
training days plus each train's history (B0 class probabilities computed on earlier days only).

| Model | Training rows | Brier >= 5 | vs B0 | ECE | AUC | Time (CPU) |
|---|---|---|---|---|---|---|
| B0 train history | 566 k history | 0.1515 | ref. | 5.6 pt | 0.675 | < 1 s |
| LightGBM, full | 843 k | 0.1466 | +3.2 % | 2.7 pt | 0.683 | 34 s |
| LightGBM, 5 000 rows + history features | 5 k | 0.1459 | +3.7 % | 3.5 pt | 0.685 | 2 s |
| **TabPFN-3**, 5 000 rows + history features | 5 k | **0.1430** | **+5.7 %** | **1.9 pt** | **0.697** | 359 s |

Paired bootstrap (2 000 resamples of the test rows): TabPFN-3 beats full LightGBM by 0.0037 Brier
(95 % CI 0.0016 to 0.0058) and B0 by 0.0086. Caveat: a single 4-day test window; rows of the same day
share disruptions, so the interval is optimistic.

Reading:
- TabPFN-3 squeezes a little more out of the same information and is better calibrated.
- The history features matter more than the data volume: LightGBM on 5 000 rows with them equals
  LightGBM on 843 000 rows without them.
- TabPFN-3 cannot be the production model: non-commercial weights (paid licence otherwise), about
  6 min per 5 000 predictions on CPU (a full test window would take hours without a GPU).

## Next
1. LightGBM + explicit train-history features (computed out-of-fold) + calibration on a held-out day.
2. Weather, school holidays, strikes and works (alert text) features; re-run each week as data grows.
3. Keep TabPFN-3 as a reference ceiling on the same benchmark; try TabPFN-2 (commercial use allowed).
