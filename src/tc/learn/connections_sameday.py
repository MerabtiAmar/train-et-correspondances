"""Same-day connection risk: will I make train B? Asked L minutes before A reaches the station.

    uv run python -m tc.learn.connections_sameday --data <dir with learning_table.parquet>

Known at question time T = planned arrival of A - L: the state of A's run and of B's run (last stop
actually passed by T: its delay, skipped stops), nothing later. Models of P(missed), fitted on
earlier days only:
- gap only: missed rate per planned gap (booking-time reference);
- remaining slack: missed rate per bucket of gap - transfer - A's delay + B's delay (known at T);
- LightGBM on pairs, raw and with isotonic calibration learnt on the last training day.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import lightgbm as lgb
import numpy as np
import polars as pl

from tc.learn.connections import TRANSFER_MIN, events, gap_baseline, pairs
from tc.learn.evaluate import CALIBRATION_GROUPS, day_groups, fit_isotonic, folds
from tc.learn.metrics import auc, brier, calibration_table, ece
from tc.learn.sameday import passed_stops, state_at
from tc.learn.table import PARIS, booking_horizon

LEADS = (60, 30, 15)
NUMERIC = [
    "gap", "slack_now", "known_delay_a", "minutes_ahead_a", "skipped_so_far_a", "has_known_a",
    "known_delay_b", "minutes_ahead_b", "skipped_so_far_b", "has_known_b", "hour", "weekday",
]  # fmt: skip
CATS = ["category", "category_b", "uic"]
MAX_TRAIN_PAIRS = 1_500_000
MAX_TEST_PAIRS = 1_000_000
PARAMS = {
    "objective": "binary", "learning_rate": 0.05, "num_leaves": 63, "min_data_in_leaf": 200,
    "feature_fraction": 0.9, "bagging_fraction": 0.8, "bagging_freq": 1, "cat_smooth": 20,
    "verbose": -1, "seed": 0,
}  # fmt: skip
STATE = ["known_delay", "skipped_so_far", "minutes_ahead", "has_known"]


def pair_state(
    all_pairs: pl.DataFrame, passed: pl.DataFrame, lead: int | np.ndarray
) -> pl.DataFrame:
    """Add the state of A and B at T = planned arrival of A - lead, and the remaining slack.
    `lead` (minutes) is one value for all pairs or one value per pair."""
    lead_col = pl.Series(
        "minutes_to_arrival", np.broadcast_to(np.asarray(lead, float), all_pairs.height)
    )
    p = (
        all_pairs.with_row_index("pid")
        .with_columns(lead_col)
        .with_columns(
            (
                pl.col("t")
                - pl.duration(seconds=(pl.col("minutes_to_arrival") * 60).round().cast(pl.Int64))
            ).alias("t_ask")
        )
    )
    a = state_at(
        p.select("pid", "start_date", pl.col("trip").alias("trip_id"), "t_ask", "rank_a", "t"),
        passed, "t_ask", "rank_a", "t", "_a",
    ).select("pid", *(f"{c}_a" for c in STATE))  # fmt: skip
    b = state_at(
        p.select(
            "pid", pl.col("start_date_b").alias("start_date"), pl.col("trip_b").alias("trip_id"),
            "t_ask", "rank_b", "t_b",
        ),
        passed, "t_ask", "rank_b", "t_b", "_b",
    ).select("pid", *(f"{c}_b" for c in STATE))  # fmt: skip
    local = pl.col("t").dt.convert_time_zone(PARIS)
    return (
        p.join(a, on="pid")
        .join(b, on="pid")
        .with_columns(
            (
                pl.col("gap")
                - TRANSFER_MIN
                - pl.col("known_delay_a").fill_null(0)
                + pl.col("known_delay_b").fill_null(0).clip(lower_bound=0)
            ).alias("slack_now"),
            (local.dt.hour() + local.dt.minute() / 60).alias("hour"),
            local.dt.weekday().alias("weekday"),
        )
        .sort("pid")
    )


def slack_key() -> pl.Expr:
    return pl.format(
        "{}|{}", pl.col("has_known_a"), pl.col("slack_now").round().clip(-15, 30).cast(pl.Int32)
    ).alias("slack_key")


def rate_by_key(train: pl.DataFrame, test: pl.DataFrame, alpha: float = 50.0) -> np.ndarray:
    """Smoothed missed rate per slack bucket."""
    miss = 1.0 - train["held"].mean()
    per = train.group_by("slack_key").agg((~pl.col("held")).sum().alias("m"), pl.len().alias("n"))
    j = (
        test.select("slack_key")
        .with_row_index("_i")
        .join(per, on="slack_key", how="left")
        .sort("_i")
    )
    m, n = j["m"].fill_null(0).to_numpy(), j["n"].fill_null(0).to_numpy()
    return (m + alpha * miss) / (n + alpha)


def matrix(df: pl.DataFrame, vocab: dict) -> np.ndarray:
    cols = [
        df[c].replace_strict(vocab[c], default=None, return_dtype=pl.Float64).to_numpy()
        for c in CATS
    ]
    cols += [df[c].cast(pl.Float64).to_numpy() for c in NUMERIC]
    return np.column_stack(cols)


def fit_predict(train: pl.DataFrame, test: pl.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """P(missed), raw and with cross-fitted isotonic calibration (see
    tc.learn.evaluate.fit_with_calibration): out-of-fold scores over day groups calibrate, a final
    model trained on every training day predicts the test pairs."""
    groups = day_groups(train)
    y_all = (~train["held"]).cast(pl.Float64).to_numpy()
    oof = np.empty(train.height)
    rounds = []
    for g in range(CALIBRATION_GROUPS):
        fit, hold = train.filter(groups != g), train.filter(groups == g)
        vocab = {
            c: {v: float(i) for i, v in enumerate(fit[c].drop_nulls().unique().to_list())}
            for c in CATS
        }
        d_fit = lgb.Dataset(matrix(fit, vocab), y_all[groups != g], categorical_feature=[0, 1, 2])
        d_hold = lgb.Dataset(matrix(hold, vocab), y_all[groups == g], reference=d_fit)
        model = lgb.train(
            PARAMS,
            d_fit,
            800,
            valid_sets=[d_hold],
            callbacks=[lgb.early_stopping(40, verbose=False)],
        )
        oof[groups == g] = model.predict(matrix(hold, vocab))
        rounds.append(model.best_iteration)
    iso = fit_isotonic(oof, y_all)
    vocab = {
        c: {v: float(i) for i, v in enumerate(train[c].drop_nulls().unique().to_list())}
        for c in CATS
    }
    final = lgb.train(
        PARAMS,
        lgb.Dataset(matrix(train, vocab), y_all, categorical_feature=[0, 1, 2]),
        max(int(np.mean(rounds)), 10),
    )
    raw = final.predict(matrix(test, vocab))
    return raw, iso.predict(raw)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    args = ap.parse_args()
    table = pl.read_parquet(args.data / "learning_table.parquet")
    arr, dep = events(table)
    all_pairs = pairs(arr, dep)
    passed = passed_stops(booking_horizon(table))
    rng = np.random.default_rng(0)
    print(f"{all_pairs.height} pairs, missed {100 * (1 - all_pairs['held'].mean()):.1f} %")
    for lead in LEADS:
        sp = pair_state(all_pairs, passed, lead).with_columns(slack_key())
        print(
            f"\n######## question asked {lead} min before train A reaches the station"
            f" (A already running for {100 * sp['has_known_a'].mean():.0f} % of pairs)"
        )
        for first, last, train_end in folds(booking_horizon(table)):
            train = sp.filter(pl.col("service_date") <= train_end)
            test = sp.filter(pl.col("service_date").is_between(first, last))
            if train.height > MAX_TRAIN_PAIRS:
                train = train[np.sort(rng.choice(train.height, MAX_TRAIN_PAIRS, replace=False))]
            if test.height > MAX_TEST_PAIRS:
                test = test[np.sort(rng.choice(test.height, MAX_TEST_PAIRS, replace=False))]
            y = (~test["held"]).cast(pl.Float64).to_numpy()
            raw, cal = fit_predict(train, test)
            preds = {
                "gap only (booking)": 1 - gap_baseline(train, test),
                "remaining slack": rate_by_key(train, test),
                "LightGBM": raw,
                "LightGBM + calibration": cal,
            }
            ref = brier(preds["gap only (booking)"], y)
            print(f"== test {first} -> {last}: {test.height} pairs, missed {100 * y.mean():.1f} %")
            for name, q in preds.items():
                b = brier(q, y)
                print(
                    f"  {name:24s} Brier {b:.4f}  ECE {100 * ece(q, y):4.1f}p  AUC {auc(q, y):.3f}"
                    f"  vs gap only {100 * (1 - b / ref):+6.1f} %"
                )
        print(
            "  calibrated (predicted -> observed miss):",
            " ".join(
                f"{100 * a:.0f}->{100 * b:.0f}%"
                for a, b, n in calibration_table(cal, y)
                if n >= 300
            ),
        )
        if lead == LEADS[-1]:
            by_slack = (
                test.with_columns(pl.col("slack_now").round().clip(-10, 20).alias("s"))
                .filter(pl.col("has_known_a"))
                .group_by((pl.col("s") // 5 * 5).alias("s5"))
                .agg(pl.len().alias("n"), (1 - pl.col("held").mean()).alias("missed"))
                .sort("s5")
            )
            print(
                "  observed missed rate by remaining slack 15 min before (A running):",
                " | ".join(
                    f"{int(r['s5']):+d}..{int(r['s5']) + 4:+d} min: {100 * r['missed']:.0f} %"
                    for r in by_slack.iter_rows(named=True)
                    if r["n"] >= 500
                ),
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
