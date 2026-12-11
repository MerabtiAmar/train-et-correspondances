# 0011 — Booking-time connection model, published nightly behind a gate

Status: accepted (2026-12-02)

## Decision
For connections asked about more than an hour ahead (most searches), the site used the observed
miss rate per arriving category and planned gap. `tc.learn.plan_model` now trains, every night on
the last 28 days, a compact LightGBM (80 trees, 15 leaves) on features the browser computes from
the timetable: gap, hour, weekday, minutes each train has run since its origin, and smoothed miss
rates of past connections at that station, with those two train numbers, with those two categories
(out of fold by day group in training, so a row never sees its own day; >= 30 connections).
Isotonic calibration is cross-fitted (ADR 0007). `site/model/plan.json` carries the trees, the
calibration and the rate tables; `site/app/plan.mjs` (`planFeatures`, `planRisk`) mirrors the
features (parity tested against Python).

Gate (amended by ADR 0012): the nightly job scores the last 4 days with a model that never saw them; the model is
published `enabled` only if it beats the rate table by >= 1 % of Brier and its ECE is <= 2 points.
Otherwise the site keeps the rate table. The live model (within 60 min) is unchanged.

## Why
Held-out (2026-11-28 to 12-01, 306 000 connections, 9.5 % missed): Brier +2.4 % vs the rate
table, ECE 1.1 pt (table 1.7), AUC 0.655 (table 0.596). Train-number rates add ~0.4 pt of the
gain; per-train-per-station rates added < 0.1 pt for 30 000 more values: left out. A compact model
(80 x 15 leaves, 105 KB gzip with the tables) beat 300 x 31 leaves on held-out days.

## Limits
Two weeks of data (each weekday seen twice), no holiday period yet; gaps beyond 30 min are clamped
to 30 (as the rate table); Ile-de-France crossings have no risk model.
