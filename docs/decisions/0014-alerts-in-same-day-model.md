# 0014 — SNCF alert text as features of the same-day connection model

Status: accepted (2026-12-11)

## Decision
The same-day model (connection.json, question 1-60 min before train A arrives) gets 10 features
from the SNCF Service Alerts in the feed at question time, 5 per train (A arriving, B leaving):
cancellation announced, delay announced, other disruption (strike, works, bus replacement, route
change, incident), any alert, largest announced delay in minutes (missing if none).

Text processing is rule-based (`tc.learn.alert_features`, mirrored in `site/app/alerts.mjs`):
1. normalise: header + description, HTML tags replaced by spaces, lower case;
2. classify: ordered keyword patterns, first match wins (cancellation, strike, works, bus, route
   change, delay, incident, information, else other);
3. extract: largest "N min" in a delay alert, capped at 180;
4. link: train number from the short trip id (`OCESN13151F` -> 13151) + Paris day of the
   period start = the connection's train and service day;
5. time: an alert counts if first seen <= question time <= last seen + 5 min (no future leak).
LightGBM learns how much each feature weighs. Held-out gain: Brier -11 %, AUC 0.825 -> 0.880
(docs/experiments/2026-12-11-alerts.md). Within the live window the model's answer replaces the
fixed 68 % floor for announced cancellations; the floor stays for searches more than 1 h ahead.
A test checks that Python and the browser compute identical features (synthetic feed and the 110
recorded alerts of tests/fixtures/alerts.pb).

## Why rules, not a learnt text model
SNCF alerts come from a few templates with a small vocabulary; categories are readable and
checkable by hand; the browser must compute exactly the training features with no download
(a TF-IDF vocabulary or an embedding model would add weight and a second implementation); 25 days
of alerts are too few to learn word weights reliably. Revisit (TF-IDF + logistic regression on
outcomes, then LightGBM on its score) when months of data exist.

## Not done
The booking-time model is unchanged: alerts appear < 24 h before the train (gain -1.1 % Brier on
questions 1-24 h ahead only).
