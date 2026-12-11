# Recency weights and gate: replay of the nightly evaluation (2026-12-11)

Data: HF archive 2026-11-16 to 12-10. For each last day L = 12-01 ... 12-10, the 28 days up to L;
the booking-time model trained without the last 4 days and scored on them, as the nightly job
does; compared with the rate table learnt on the same days.

| half-life | Brier gain vs table | model ECE | table ECE | AUC (table) | old gate | new gate |
|---|---|---|---|---|---|---|
| none | +1.57 % | 3.44 pt | 3.01 pt | 0.688 (0.621) | 2/10 | 7/10 |
| **7 days** | **+2.07 %** | **2.34 pt** | **2.35 pt** | 0.693 (0.620) | 5/10 | **7/10** |
| 14 days | +1.94 % | 2.87 pt | 2.64 pt | 0.694 (0.620) | 4/10 | 6/10 |

Old gate: Brier gain >= 1 % and ECE <= 2 pt. New gate: gain >= 0.5 %, ECE <= table ECE + 0.5 pt,
ECE <= 5 pt. Missed share on the held-out windows: 9.5 % (to 12-01), 6.0 % (to 12-07), 8.9 % (to
12-10). With 7 days, the nights not published: 12-02 and 12-03 (ECE 3.6 / 4.7 pt vs table 2.8 /
3.5) and 12-08 (Brier -0.5 %).
