# Booking-time connection model (2026-12-02)

Data: HF archive 2026-11-17 to 12-01 (15 full days), 1 334 971 connections (gap 5-30 min).
Held-out: last 4 days (306 386 connections, 9.45 % missed), model trained on the 11 days before.
Reference: the site's rate table (miss rate per arriving category x rounded gap).

| features (lr 0.05, 300 x 31 leaves) | Brier gain | ECE | AUC |
|---|---|---|---|
| gap, hour, weekday | -0.8 % | 1.43 | 0.533 |
| + run times of both trains | +0.6 % | 1.31 | 0.586 |
| + station and category rates | +1.6 % | 1.13 | 0.625 |
| + train-number rates (all) | +1.7 % | 1.13 | 0.631 |
| + train-at-station rates (A, B) | +1.8 % | 1.01 | 0.629 |

| size (all features) | Brier gain | ECE | AUC | trees |
|---|---|---|---|---|
| lr 0.05, 300 x 31 | +1.8 % | 1.02 | 0.632 | 750 KB |
| lr 0.1, 150 x 15 | +1.9 % | 1.12 | 0.636 | 178 KB |
| **lr 0.1, 80 x 15 (kept)** | **+2.4 %** | **1.11** | **0.655** | 95 KB |
| lr 0.15, 100 x 7 | +2.1 % | 1.19 | 0.643 | 52 KB |
| kept, without train-number rates | +1.7 % | 1.12 | 0.633 | |

Rate table on the same days: ECE 1.70, AUC 0.596. Kept model published (gate: >= 1 % Brier,
ECE <= 2 pt). Examples (2026-12-03 timetable): ICE 9578 Strasbourg -> Paris Est, 29 min: 9 % ->
31 %; Marseille -> Lyon Part-Dieu -> Grenoble, 22 min: 17 % -> 9 %.
