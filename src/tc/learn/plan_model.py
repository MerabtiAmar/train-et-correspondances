"""Booking-time connection model: probability of missing a connection planned ahead (more than
an hour before, when the live model does not apply), from what the timetable tells.

Features (site/app/plan.mjs computes the same from geo/timetable-*.json and the tables exported
here):
- gap: planned minutes between A's arrival and B's departure (5-30; the site clamps longer ones);
- hour: planned arrival of A, Paris time. No weekday: with 4-8 weekends of data, the trees
  learnt one bad weekend as "weekends are risky" (replay of 10 nights 2026-12-04..13: without it
  +3.2 % vs the rate table instead of +2.0 %, better 10 nights out of 10 instead of 7, weekends
  +3.5 % instead of -4.5 %; docs/experiments/2026-12-14-four-week-review.md);
- run_a: minutes since A left its origin; run_b: minutes since B left its origin (0: starts here);
- station, train_a, train_b, cat_a, cat_b: smoothed miss rates of past connections at that station,
  with that arriving / departing train number, with that arriving / departing category (null
  under MIN_N connections). Rates are learnt out of fold (day groups) for training, on every day
  for export, so a row never sees its own day.

The nightly job (tc.learn.demo_model) trains it on the last 28 days, scores the last TEST_DAYS
days with a model that never saw them, and publishes it only if it beats the current rate table
(category x gap) on those days and stays calibrated (GATE_*): the site falls back to the table
otherwise.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import lightgbm as lgb
import numpy as np
import polars as pl

from tc.learn.calibration import Isotonic
from tc.learn.connections import GAP_MAX, GAP_MIN, TRANSFER_MIN
from tc.learn.evaluate import CALIBRATION_GROUPS, day_groups, fit_isotonic
from tc.learn.metrics import auc, brier, ece
from tc.learn.recency import recency_weights
from tc.learn.site_data import connection_rates

PARIS = "Europe/Paris"
FEATURES = ["gap", "hour", "run_a", "run_b"] + [
    "station",
    "train_a",
    "train_b",
    "cat_a",
    "cat_b",
]
KEYS = {  # rate feature -> pair column it is keyed on
    "station": "uic",
    "train_a": "train",
    "train_b": "train_b",
    "cat_a": "category",
    "cat_b": "category_b",
}
ALPHA = 50.0  # smoothing of the rates towards the overall miss rate
MIN_N = 30  # connections needed for a rate (else null)
PARAMS = {
    "objective": "binary", "learning_rate": 0.1, "num_leaves": 15, "min_data_in_leaf": 1000,
    "feature_fraction": 0.9, "lambda_l2": 1.0, "verbose": -1, "seed": 0, "num_threads": 0,
}  # fmt: skip
ROUNDS = 80  # compact (95 KB of trees) and better on held-out days than 300 x 31 leaves
TEST_DAYS = 4
# Gate, on the held-out days: more accurate than the rate table the site would show instead, and
# calibrated either well (within 2 points) or no worse than that table, never off by more than 5
# points. (The 2-point bound alone kept the model off from 2026-12-03 to 12-10 while the table
# itself was off by 2-4 points; the relative bound alone refused 0.8 pt against 0.3 pt.)
GATE_BRIER_GAIN = 0.005
GATE_ECE_GOOD = 0.02
GATE_ECE_MARGIN = 0.005
GATE_ECE_MAX = 0.05


def with_basic_features(all_pairs: pl.DataFrame, table: pl.DataFrame) -> pl.DataFrame:
    """Pairs (tc.learn.connections.pairs) + gap/hour/weekday/run_a/run_b and the label."""
    origin = (
        table.filter(pl.col("is_first"))
        .select(
            "start_date", pl.col("trip_id").alias("trip"), pl.col("planned_dep").alias("origin")
        )
        .unique(["start_date", "trip"])
    )
    origin_b = origin.rename({"start_date": "start_date_b", "trip": "trip_b", "origin": "origin_b"})
    local = pl.col("t").dt.convert_time_zone(PARIS)
    minutes = lambda a, b: (pl.col(a) - pl.col(b)).dt.total_seconds() / 60  # noqa: E731
    return (
        all_pairs.join(origin, on=["start_date", "trip"], how="left")
        .join(origin_b, on=["start_date_b", "trip_b"], how="left")
        .with_columns(
            (local.dt.hour() + local.dt.minute() / 60).alias("hour"),
            local.dt.weekday().alias("weekday"),
            minutes("t", "origin").alias("run_a"),
            minutes("t_b", "origin_b").alias("run_b"),
            (~pl.col("held")).cast(pl.Float64).alias("missed"),
        )
    )


def with_weights(df: pl.DataFrame) -> pl.DataFrame:
    """Recency weight column `_w` (tc.learn.recency), unless there is one already."""
    return df if "_w" in df.columns else df.with_columns(pl.Series("_w", recency_weights(df)))


def weighted_rate(df: pl.DataFrame) -> float:
    df = with_weights(df)
    return float((df["missed"] * df["_w"]).sum() / df["_w"].sum())


def rate_tables(df: pl.DataFrame, prior: float) -> dict[str, dict[str, float]]:
    """Smoothed, recency-weighted miss rate per key value (station, trains, categories) with
    >= MIN_N connections."""
    df = with_weights(df)
    out = {}
    for name, col in KEYS.items():
        g = df.group_by(col).agg(
            (pl.col("missed") * pl.col("_w")).sum().alias("m"),
            pl.col("_w").sum().alias("w"),
            pl.len().alias("n"),
        )
        g = g.filter((pl.col("n") >= MIN_N) & pl.col(col).is_not_null())
        r = ((g["m"] + ALPHA * prior) / (g["w"] + ALPHA)).round(3)
        out[name] = dict(zip(g[col].cast(pl.Utf8).to_list(), r.to_list(), strict=True))
    return out


def apply_rates(df: pl.DataFrame, tables: dict[str, dict[str, float]]) -> pl.DataFrame:
    return df.with_columns(
        pl.col(col)
        .cast(pl.Utf8)
        .replace_strict(tables[name], default=None, return_dtype=pl.Float64)
        .alias(name)
        for name, col in KEYS.items()
    )


def out_of_fold(df: pl.DataFrame) -> pl.DataFrame:
    """Rates for each day group learnt on the other groups only."""
    df = with_weights(df)
    groups = day_groups(df)
    parts = []
    for g in range(CALIBRATION_GROUPS):
        rest = df.filter(groups != g)
        parts.append(apply_rates(df.filter(groups == g), rate_tables(rest, weighted_rate(rest))))
    return pl.concat(parts)


def matrix(df: pl.DataFrame, features: list[str] = FEATURES) -> np.ndarray:
    return np.column_stack([df[c].cast(pl.Float64).to_numpy() for c in features])


def fit(train: pl.DataFrame, features: list[str] = FEATURES) -> tuple[lgb.Booster, Isotonic]:
    """Model on out-of-fold rates + cross-fitted isotonic calibration (ADR 0007), recent days
    weighing more in the rates, the trees and the calibration (tc.learn.recency)."""
    enc = out_of_fold(with_weights(train))
    y = enc["missed"].to_numpy()
    w = enc["_w"].to_numpy()
    groups = day_groups(enc)
    oof = np.empty(enc.height)
    for g in range(CALIBRATION_GROUPS):
        part = groups != g
        x = matrix(enc.filter(part), features)
        m = lgb.train(PARAMS, lgb.Dataset(x, y[part], weight=w[part]), ROUNDS)
        oof[~part] = m.predict(matrix(enc.filter(~part), features))
    model = lgb.train(PARAMS, lgb.Dataset(matrix(enc, features), y, weight=w), ROUNDS)
    return model, fit_isotonic(oof, y, weights=w)


def table_risk(rates: dict, df: pl.DataFrame) -> np.ndarray:
    """The site's current booking-time risk (plan.mjs rateRisk): category x rounded gap."""
    gaps = rates["gaps"]
    g = df["gap"].round().clip(gaps[0], gaps[-1]).cast(pl.Int64).to_numpy() - gaps[0]
    star = np.array(rates["rates"]["*"], float)
    out = star[g]
    for cat, row in rates["rates"].items():
        m = (df["category"] == cat).to_numpy()
        out[m] = np.array(row, float)[g[m]]
    return out


def held_out(data: pl.DataFrame, features: list[str] = FEATURES) -> dict:
    """Train without the last TEST_DAYS days, score them; compare with the rate table."""
    days = sorted(data["service_date"].unique().to_list())
    test_days = days[-TEST_DAYS:]
    train = data.filter(~pl.col("service_date").is_in(test_days))
    test = data.filter(pl.col("service_date").is_in(test_days))
    model, iso = fit(train, features)
    test = apply_rates(test, rate_tables(train, weighted_rate(train)))
    y = test["missed"].to_numpy()
    q = iso.predict(model.predict(matrix(test, features)))
    ref = table_risk(connection_rates(train), test)
    b_model, b_ref = brier(q, y), brier(ref, y)
    return {
        "days": [str(test_days[0]), str(test_days[-1])], "pairs": test.height,
        "missed_rate": round(float(y.mean()), 4), "brier": round(b_model, 5),
        "brier_rate_table": round(b_ref, 5), "brier_gain": round(1 - b_model / b_ref, 4),
        "ece": round(ece(q, y), 4), "ece_rate_table": round(ece(ref, y), 4),
        "auc": round(auc(q, y), 4), "auc_rate_table": round(auc(ref, y), 4),
    }  # fmt: skip


def passes_gate(metrics: dict) -> bool:
    ece_limit = min(max(GATE_ECE_GOOD, metrics["ece_rate_table"] + GATE_ECE_MARGIN), GATE_ECE_MAX)
    return metrics["brier_gain"] >= GATE_BRIER_GAIN and metrics["ece"] <= ece_limit


def train_and_export(all_pairs: pl.DataFrame, table: pl.DataFrame, out: Path, days: list) -> dict:
    """Held-out check, then the model on every day, written to out/model/plan.json with
    `enabled` set by the gate. Returns the held-out metrics."""
    from tc.learn.demo_model import calibration_points, compact_tree

    data = with_basic_features(all_pairs, table).filter(pl.col("service_date").is_in(days))
    metrics = held_out(data)
    enabled = passes_gate(metrics)
    model, iso = fit(data)
    prior = weighted_rate(data)
    spec = {
        "kind": "connection-miss-probability-planned", "version": 1, "enabled": enabled,
        "features": FEATURES, "transfer_min": TRANSFER_MIN, "gap_range": [GAP_MIN, GAP_MAX],
        "rates": rate_tables(data, prior),
        "trees": [compact_tree(t["tree_structure"]) for t in model.dump_model()["tree_info"]],
        "calibration": calibration_points(iso),
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "data_days": [str(min(days)), str(max(days))], "pairs": data.height,
        "held_out": metrics,
        "gate": {"brier_gain_min": GATE_BRIER_GAIN, "ece_good": GATE_ECE_GOOD,
                 "ece_vs_rate_table_max": GATE_ECE_MARGIN, "ece_max": GATE_ECE_MAX},
    }  # fmt: skip
    check = apply_rates(data.head(200), spec["rates"])
    from tc.learn.demo_model import predict_exported

    mine = np.array([predict_exported(spec, list(row))[0] for row in matrix(check)])
    if not np.allclose(model.predict(matrix(check)), mine, atol=1e-9):
        raise SystemExit("exported plan trees disagree with LightGBM")
    (out / "model").mkdir(parents=True, exist_ok=True)
    (out / "model" / "plan.json").write_text(
        json.dumps(spec, separators=(",", ":")), encoding="utf-8"
    )
    return metrics
