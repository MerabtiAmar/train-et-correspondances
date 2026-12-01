"""Same-day horizon: what the delay already observed upstream adds to the booking-time model.

    uv run python -m tc.learn.sameday --data <dir with learning_table.parquet>

For a target stop k asked about L minutes before its planned time (T = planned_k - L), the only
real-time facts used are those of stops of the same run already passed at T: a stop j counts when
planned_j + realised delay_j <= T (skipped stops count at their planned time). From the last such
stop we take its delay, how many stops were skipped so far, and the planned minutes left to k.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import polars as pl

from tc.learn import baseline
from tc.learn.evaluate import fit_lightgbm, folds, scores
from tc.learn.table import CANCELLED, NUMERIC, RUN, booking_horizon

LEADS = (60, 30, 15)
SAMEDAY = ["known_delay", "skipped_so_far", "minutes_ahead", "has_known"]


def add_sameday(table: pl.DataFrame, lead_min: int) -> pl.DataFrame:
    skipped = pl.col("label") == CANCELLED
    passed = (
        table.select(
            *RUN,
            pl.when(skipped)
            .then(pl.col("planned"))
            .otherwise(
                pl.col("planned")
                + pl.duration(seconds=(pl.col("delay_min") * 60).round().cast(pl.Int64))
            )
            .alias("t_pass"),
            pl.when(skipped).then(None).otherwise(pl.col("delay_min")).alias("known_delay"),
            skipped.cast(pl.Int32).alias("_skip"),
            pl.col("planned").alias("planned_known"),
            pl.col("stop_rank").alias("rank_known"),
        )
        .sort("t_pass")
        .with_columns(pl.col("_skip").cum_sum().over(RUN).alias("skipped_so_far"))
        .drop("_skip")
    )
    asked = table.with_columns(
        (pl.col("planned") - pl.duration(minutes=lead_min)).alias("t_ask")
    ).sort("t_ask")
    out = asked.join_asof(
        passed,
        left_on="t_ask",
        right_on="t_pass",
        by=RUN,
        strategy="backward",
        check_sortedness=False,
    )
    # Never use the target stop itself or a later one (only possible for absurdly early trains).
    valid = pl.col("rank_known").is_not_null() & (pl.col("rank_known") < pl.col("stop_rank"))
    return out.with_columns(
        pl.when(valid).then(pl.col("known_delay")).otherwise(None).alias("known_delay"),
        pl.when(valid).then(pl.col("skipped_so_far")).otherwise(0).alias("skipped_so_far"),
        pl.when(valid)
        .then((pl.col("planned") - pl.col("planned_known")).dt.total_minutes())
        .otherwise(None)
        .alias("minutes_ahead"),
        valid.alias("has_known"),
    ).drop("t_ask", "t_pass", "planned_known", "rank_known")


def known_bucket() -> pl.Expr:
    """Coarse state of the train at question time, for the persistence baseline."""
    d = pl.col("known_delay")
    return (
        pl.when(~pl.col("has_known"))
        .then(pl.lit("not started"))
        .when(pl.col("skipped_so_far") > 0)
        .then(pl.lit("skipping"))
        .when(d < 2)
        .then(pl.lit("<2"))
        .when(d < 5)
        .then(pl.lit("2-5"))
        .when(d < 10)
        .then(pl.lit("5-10"))
        .when(d < 20)
        .then(pl.lit("10-20"))
        .otherwise(pl.lit(">=20"))
        .alias("known_bucket")
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    args = ap.parse_args()
    table = booking_horizon(pl.read_parquet(args.data / "learning_table.parquet"))
    numeric = NUMERIC + SAMEDAY
    for first, last, train_end in folds(table):
        print(f"\n== test {first} -> {last} (train up to {train_end})")
        print(
            f"  {'model':34s} {'Brier>=5':>9s} {'ECE':>6s} {'AUC':>6s} {'vs B0':>7s} {'vs booking':>10s}"
        )
        base = None
        for lead in LEADS:
            t = add_sameday(table, lead).with_columns(known_bucket())
            train = t.filter(pl.col("service_date") <= train_end)
            test = t.filter(pl.col("service_date").is_between(first, last))
            y = test["label"].to_numpy()
            if base is None:
                b0 = scores(baseline.hierarchical(train, test), y)
                booking = scores(fit_lightgbm(train, test)[0], y)
                base = (b0["brier_late"], booking["brier_late"])
                for name, r in (("B0 (booking)", b0), ("LightGBM booking", booking)):
                    print(
                        f"  {name:34s} {r['brier_late']:9.4f} {100 * r['ece_late']:5.1f}p"
                        f" {r['auc_late']:6.3f} {100 * (1 - r['brier_late'] / base[0]):+6.1f} %"
                    )
            started = 100 * test["has_known"].mean()
            persist = scores(baseline.hierarchical(train, test, levels=(("known_bucket",),)), y)
            sameday = scores(fit_lightgbm(train, test, numeric)[0], y)
            for name, r in (
                (f"persistence, {lead} min before", persist),
                (f"LightGBM same day, {lead} min before", sameday),
            ):
                print(
                    f"  {name:34s} {r['brier_late']:9.4f} {100 * r['ece_late']:5.1f}p {r['auc_late']:6.3f}"
                    f" {100 * (1 - r['brier_late'] / base[0]):+6.1f} % {100 * (1 - r['brier_late'] / base[1]):+9.1f} %"
                )
            print(f"    (train already running at question time for {started:.0f} % of test rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
