# 0016 — Train punctuality per station on the site (descriptive, booking time)

Status: accepted (2026-12-11)

## Decision
Every ride shows how its train arrived at the traveller's station over the last 4 weeks: on time
(< 5 min), 5-15 min, 15 min or more, cancelled; direct journeys show "à l'heure X % · 15 min+ Y %"
under their pill. Estimate: recency-weighted class shares (half-life 14 days) shrunk through
brand > line > line x station > train x station (Dirichlet, 20 pseudo-observations per level),
`tc.learn.punctuality`; few passages lean on the line at that station, an unknown train on its
category. Files written by the nightly job, sharded by train number so a search loads ~1-6 small
files. Held-out scores (last 4 days) are published on modeles.html.
Wording and bar replaced by ADR 0019 (ten dots, "7 fois sur 10").

## Why descriptive rather than the LightGBM delay model
The plan (P2) asks for 10 % less error than B0 before showing a train-delay model; LightGBM is at
+4-5 % (docs/experiments/2026-12-01-first-model.md). The plan's fallback is a descriptive product:
these shares are what happened, calibrated within 1-2 points on held-out days when the period is
steady (docs/experiments/2026-12-11-train-punctuality.md), and phrased as the past 4 weeks.
