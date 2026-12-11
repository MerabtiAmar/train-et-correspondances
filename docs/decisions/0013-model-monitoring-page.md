# 0013 — Model monitoring page on the site (not MLflow)

Status: accepted (2026-12-11)

## Decision
`site/modeles.html` (+ `site/app/models.mjs`, plain SVG charts, no dependency) shows every model
metric since the first models went online (2026-12-01): status of each model (published or held
back by the gate, and why), the daily check of the published models on a day they never saw
(observed vs announced miss rate, calibration error, AUC, reliability curve per day), the held-out
evaluation of each retrain, training volume, and a table of all retrains. It reads
`site/model/history.json` (one entry per retrain, appended by the nightly job) and
`site/model/monitoring.json` (`tc.learn.monitor`), so it updates on every retrain; it refreshes
itself every 10 min. Both files were rebuilt back to 2026-12-01 from the model versions kept in git
and the archived data.

## Why not MLflow
MLflow tracks experiments for the people training models and needs a running server (local, or a
paid host). The owner wants a page that is always online, free, readable on a phone and updated by
the existing nightly job: a static page on the Cloudflare site fits the 0 EUR constraint and adds no
service to run. MLflow stays an option for local experiments (CLAUDE.md stack).
