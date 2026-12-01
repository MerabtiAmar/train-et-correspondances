"""Connection backtest: does "arrival of train A + transfer time <= departure of train B" hold?

    uv run python -m tc.learn.connections --data <dir with learning_table.parquet>

Pairs: same station, A arrives (not its origin), B leaves (not its terminus), different runs,
planned gap 5-30 min, trains only (no coaches), published plan only. Held when neither train is
cancelled there and arr_delay_A - dep_delay_B <= gap - TRANSFER_MIN.

Models for P(held), all fitted on earlier days only (docs/PLAN.md: start with independence):
- gap baseline: observed hold rate per planned gap (minutes);
- independence: delay distributions of A on arrival and B on departure (1-minute bins, cancelled
  as an extra bin), each from its own history at that station, shrunk to the train then the brand.
"""

from __future__ import annotations

import argparse
from datetime import timedelta
from pathlib import Path

import lightgbm as lgb
import numpy as np
import polars as pl

from tc.learn import baseline, metrics
from tc.learn.evaluate import folds
from tc.learn.table import CANCELLED, PARIS, booking_horizon

TRANSFER_MIN = 3
GAP_MIN, GAP_MAX = 5, 30
MAX_DELAY = 60  # delay bins 0..60 (60 = 60 min or more); bin 61 = cancelled
CANC_BIN = MAX_DELAY + 1
N_BINS = MAX_DELAY + 2
BUCKET_S = 1800  # pairing uses 30-min buckets (= GAP_MAX) on each side
MAX_TEST_PAIRS = 1_000_000


def is_train() -> pl.Expr:
    cat = pl.col("category").fill_null("")
    return ~cat.str.starts_with("Car") & ~cat.str.starts_with("Navette")


def delay_bin(delay_col: str) -> pl.Expr:
    return (
        pl.when(pl.col("label") == CANCELLED)
        .then(CANC_BIN)
        .otherwise(pl.col(delay_col).fill_null(0).floor().clip(0, MAX_DELAY))
        .cast(pl.Int32)
    )


def events(table: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Arrival events (candidate train A) and departure events (candidate train B)."""
    t = booking_horizon(table).filter(is_train())
    arr = t.filter(~pl.col("is_first")).select(
        "service_date", "start_date", "stop_rank", "uic", "brand", "train", "category",
        pl.col("trip_id").alias("trip"), pl.col("planned_arr").alias("t"),
        pl.col("arr_delay_min").fill_null(0).alias("delay"), delay_bin("arr_delay_min").alias("bin"),
    )  # fmt: skip
    dep = t.filter(~pl.col("is_last")).select(
        "service_date", "start_date", "stop_rank", "uic", "brand", "train", "category",
        pl.col("trip_id").alias("trip"), pl.col("planned_dep").alias("t"),
        pl.col("dep_delay_min").fill_null(0).alias("delay"), delay_bin("dep_delay_min").alias("bin"),
    )  # fmt: skip
    return arr.with_row_index("ia"), dep.with_row_index("ib")


def pairs(arr: pl.DataFrame, dep: pl.DataFrame, transfer: int = TRANSFER_MIN) -> pl.DataFrame:
    a = arr.select(
        "ia", "service_date", "start_date", "uic", "trip", "train", "category", "t", "delay", "bin",
        pl.col("stop_rank").alias("rank_a"),
        (pl.col("t").dt.epoch("s") // BUCKET_S).alias("k"),
    )  # fmt: skip
    d = dep.select(
        "ib", "uic", pl.col("trip").alias("trip_b"), pl.col("train").alias("train_b"),
        pl.col("category").alias("category_b"), pl.col("start_date").alias("start_date_b"),
        pl.col("stop_rank").alias("rank_b"),
        pl.col("t").alias("t_b"), pl.col("delay").alias("delay_b"), pl.col("bin").alias("bin_b"),
        (pl.col("t").dt.epoch("s") // BUCKET_S).alias("k"),
    )  # fmt: skip
    same = a.join(d, on=["uic", "k"])
    nxt = a.join(d.with_columns(pl.col("k") - 1), on=["uic", "k"])  # departure in the next bucket
    gap = (pl.col("t_b") - pl.col("t")).dt.total_seconds() / 60
    out = (
        pl.concat([same, nxt])
        .with_columns(gap.alias("gap"))
        .filter(
            pl.col("gap").is_between(GAP_MIN, GAP_MAX)
            & (pl.col("trip") != pl.col("trip_b"))
            & (pl.col("train") != pl.col("train_b"))
        )
    )
    held = (
        (pl.col("bin") != CANC_BIN)
        & (pl.col("bin_b") != CANC_BIN)
        & (pl.col("delay") - pl.col("delay_b") <= pl.col("gap") - transfer)
    )
    return out.with_columns(held.alias("held")).drop("k")


def hold_probability(p_a: np.ndarray, p_b: np.ndarray, slack: np.ndarray) -> np.ndarray:
    """P(delay_A - delay_B <= slack, nobody cancelled) for independent binned delays.
    p_a, p_b: (n, N_BINS) distributions; slack: (n,) minutes of margin (gap - transfer)."""
    delays = np.arange(MAX_DELAY + 1)
    # tail[:, t] = P(B leaves with delay >= t, not cancelled), t = 0..MAX_DELAY+1
    tail = np.zeros((len(p_b), MAX_DELAY + 2))
    tail[:, : MAX_DELAY + 1] = np.cumsum(p_b[:, MAX_DELAY::-1], axis=1)[:, ::-1]
    need = np.clip(delays[None, :] - np.floor(slack)[:, None], 0, MAX_DELAY + 1).astype(int)
    return np.sum(p_a[:, : MAX_DELAY + 1] * np.take_along_axis(tail, need, axis=1), axis=1)


def gap_baseline(
    train_pairs: pl.DataFrame, test_pairs: pl.DataFrame, alpha: float = 50.0
) -> np.ndarray:
    rate = train_pairs["held"].mean()
    per_gap = train_pairs.group_by(pl.col("gap").round()).agg(
        pl.col("held").sum().alias("h"), pl.len().alias("n")
    )
    j = (
        test_pairs.select(pl.col("gap").round())
        .with_row_index("_i")
        .join(per_gap, on="gap", how="left")
        .sort("_i")
    )
    h, n = j["h"].fill_null(0).to_numpy(), j["n"].fill_null(0).to_numpy()
    return (h + alpha * rate) / (n + alpha)


LEVELS = (("brand",), ("brand", "train"), ("brand", "train", "uic"))


def independence(
    arr: pl.DataFrame, dep: pl.DataFrame, train_end, test_pairs: pl.DataFrame
) -> np.ndarray:
    hist_a = arr.filter(pl.col("service_date") <= train_end)
    hist_b = dep.filter(pl.col("service_date") <= train_end)
    ia = test_pairs["ia"].unique().sort()
    ib = test_pairs["ib"].unique().sort()
    p_a = baseline.hierarchical(hist_a, arr[ia], LEVELS, 20.0, "bin", N_BINS)
    p_b = baseline.hierarchical(hist_b, dep[ib], LEVELS, 20.0, "bin", N_BINS)
    pos_a = np.searchsorted(ia.to_numpy(), test_pairs["ia"].to_numpy())
    pos_b = np.searchsorted(ib.to_numpy(), test_pairs["ib"].to_numpy())
    slack = (test_pairs["gap"] - TRANSFER_MIN).to_numpy()
    out = np.empty(test_pairs.height)
    for s in range(0, test_pairs.height, 200_000):
        e = s + 200_000
        out[s:e] = hold_probability(p_a[pos_a[s:e]], p_b[pos_b[s:e]], slack[s:e])
    return out


def report_rates(all_pairs: pl.DataFrame) -> None:
    gap_bucket = (
        pl.when(pl.col("gap") < 10).then(pl.lit("5-9 min"))
        .when(pl.col("gap") < 15).then(pl.lit("10-14 min"))
        .when(pl.col("gap") < 20).then(pl.lit("15-19 min"))
        .otherwise(pl.lit("20-30 min"))
    )  # fmt: skip
    print("\n== missed connections, all observed pairs (transfer time 3 min)")
    rates = (
        all_pairs.with_columns(gap_bucket.alias("gap_bucket"))
        .group_by("gap_bucket", "category")
        .agg(pl.len().alias("n"), (1 - pl.col("held").mean()).alias("missed"))
        .filter(pl.col("n") >= 2000)
        .sort("gap_bucket", "n", descending=[False, True])
    )
    for gb in ("5-9 min", "10-14 min", "15-19 min", "20-30 min"):
        rows = rates.filter(pl.col("gap_bucket") == gb).head(4).iter_rows(named=True)
        print(
            f"  {gb:10s}",
            " | ".join(
                f"arriving {r['category']}: {100 * r['missed']:.1f} % missed (n={r['n']})"
                for r in rows
            ),
        )
    cancelled = (pl.col("bin") == CANC_BIN) | (pl.col("bin_b") == CANC_BIN)
    why = (
        all_pairs.with_columns(gap_bucket.alias("gap_bucket"))
        .group_by("gap_bucket")
        .agg(
            (1 - pl.col("held").mean()).alias("missed"),
            cancelled.mean().alias("by_cancellation"),
        )
        .sort("gap_bucket")
    )
    print(
        "  why missed (share of all pairs): "
        + " | ".join(
            f"{r['gap_bucket']}: {100 * r['missed']:.1f} % = {100 * r['by_cancellation']:.1f} % cancellation"
            f" + {100 * (r['missed'] - r['by_cancellation']):.1f} % delay"
            for r in why.iter_rows(named=True)
        )
    )


CONTEXT_DAYS = 3
MAX_CONTEXT_PAIRS = 400_000
DIRECT_PARAMS = {
    "objective": "binary", "learning_rate": 0.05, "num_leaves": 31, "min_data_in_leaf": 200,
    "feature_fraction": 0.9, "cat_smooth": 20, "verbose": -1, "seed": 0,
}  # fmt: skip


def direct_features(df: pl.DataFrame, p_hold: np.ndarray, vocab: dict) -> np.ndarray:
    local = df["t"].dt.convert_time_zone(PARIS)
    cols = [
        df["gap"].to_numpy(),
        p_hold,
        (local.dt.hour() + local.dt.minute() / 60).to_numpy(),
        local.dt.weekday().to_numpy(),
    ]
    for c in ("category", "category_b", "uic"):
        cols.append(
            df[c].replace_strict(vocab[c], default=None, return_dtype=pl.Float64).to_numpy()
        )
    return np.column_stack(cols).astype(float)


def direct_model(arr, dep, all_pairs, train_end, test_pairs, p_hold_test, rng) -> np.ndarray:
    """LightGBM on observed pairs of the last CONTEXT_DAYS training days. Its independence feature
    uses only history before those days, so no pair sees its own outcome. Returns P(missed)."""
    ctx_start = train_end - timedelta(days=CONTEXT_DAYS - 1)
    ctx = all_pairs.filter(pl.col("service_date").is_between(ctx_start, train_end))
    if ctx.height > MAX_CONTEXT_PAIRS:
        ctx = ctx[np.sort(rng.choice(ctx.height, MAX_CONTEXT_PAIRS, replace=False))]
    p_hold_ctx = independence(arr, dep, ctx_start - timedelta(days=1), ctx)
    vocab = {
        c: {v: float(i) for i, v in enumerate(ctx[c].drop_nulls().unique().to_list())}
        for c in ("category", "category_b", "uic")
    }
    x_ctx = direct_features(ctx, p_hold_ctx, vocab)
    y_ctx = (~ctx["held"]).cast(pl.Float64).to_numpy()
    model = lgb.train(DIRECT_PARAMS, lgb.Dataset(x_ctx, y_ctx, categorical_feature=[4, 5, 6]), 300)
    return model.predict(direct_features(test_pairs, p_hold_test, vocab))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    args = ap.parse_args()
    table = pl.read_parquet(args.data / "learning_table.parquet")
    arr, dep = events(table)
    all_pairs = pairs(arr, dep)
    per_day = all_pairs.group_by("service_date").len()["len"]
    print(
        f"{all_pairs.height} connection pairs ({per_day.median():.0f} per day), "
        f"missed {100 * (1 - all_pairs['held'].mean()):.1f} %"
    )
    report_rates(all_pairs)
    rng = np.random.default_rng(0)
    for first, last, train_end in folds(booking_horizon(table)):
        train_pairs = all_pairs.filter(pl.col("service_date") <= train_end)
        test_pairs = all_pairs.filter(pl.col("service_date").is_between(first, last))
        if test_pairs.height > MAX_TEST_PAIRS:
            keep = np.sort(rng.choice(test_pairs.height, MAX_TEST_PAIRS, replace=False))
            test_pairs = test_pairs[keep]
        y_miss = (~test_pairs["held"]).cast(pl.Float64).to_numpy()
        p_hold = independence(arr, dep, train_end, test_pairs)
        preds = {
            "constant": np.full(len(y_miss), 1 - train_pairs["held"].mean()),
            "gap only": 1 - gap_baseline(train_pairs, test_pairs),
            "independence (train history)": 1 - p_hold,
            "LightGBM on pairs": direct_model(
                arr, dep, all_pairs, train_end, test_pairs, p_hold, rng
            ),
        }
        ref = metrics.brier(preds["gap only"], y_miss)
        print(
            f"\n== test {first} -> {last}: {test_pairs.height} pairs, missed {100 * y_miss.mean():.1f} %"
        )
        print(f"  {'model':30s} {'Brier':>7s} {'ECE':>6s} {'AUC':>6s} {'vs gap only':>12s}")
        for name, q in preds.items():
            b = metrics.brier(q, y_miss)
            print(
                f"  {name:30s} {b:7.4f} {100 * metrics.ece(q, y_miss):5.1f}p {metrics.auc(q, y_miss):6.3f}"
                f" {100 * (1 - b / ref):+10.1f} %"
            )
        q = preds["LightGBM on pairs"]
        print(
            "  calibration LightGBM on pairs (predicted -> observed miss):",
            " ".join(
                f"{100 * a:.0f}->{100 * b:.0f}%"
                for a, b, n in metrics.calibration_table(q, y_miss)
                if n >= 200
            ),
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
