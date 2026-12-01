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
from tc.learn.evaluate import fit_lightgbm, fit_with_calibration, folds
from tc.learn.metrics import auc, brier, ece
from tc.learn.table import CANCELLED, NUMERIC, RUN, booking_horizon

LEADS = (60, 30, 15)
SAMEDAY = ["known_delay", "skipped_so_far", "minutes_ahead", "has_known"]


def passed_stops(table: pl.DataFrame) -> pl.DataFrame:
    """Per run and stop: when it was actually passed, its delay, skipped stops so far."""
    skipped = pl.col("label") == CANCELLED
    return (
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


def state_at(
    rows: pl.DataFrame,
    passed: pl.DataFrame,
    t_ask: str,
    rank: str,
    target_time: str,
    suffix: str = "",
) -> pl.DataFrame:
    """State of each row's run at time `t_ask`, from stops ranked before `rank` only.
    `rows` carries the RUN columns of the run to look at; new columns get `suffix`."""
    out = rows.sort(t_ask).join_asof(
        passed.rename({c: f"{c}__p" for c in ("known_delay", "skipped_so_far")}),
        left_on=t_ask,
        right_on="t_pass",
        by=RUN,
        strategy="backward",
        check_sortedness=False,
    )
    valid = pl.col("rank_known").is_not_null() & (pl.col("rank_known") < pl.col(rank))
    return out.with_columns(
        pl.when(valid).then(pl.col("known_delay__p")).otherwise(None).alias(f"known_delay{suffix}"),
        pl.when(valid)
        .then(pl.col("skipped_so_far__p"))
        .otherwise(0)
        .alias(f"skipped_so_far{suffix}"),
        pl.when(valid)
        .then((pl.col(target_time) - pl.col("planned_known")).dt.total_minutes())
        .otherwise(None)
        .alias(f"minutes_ahead{suffix}"),
        valid.alias(f"has_known{suffix}"),
    ).drop("t_pass", "planned_known", "rank_known", "known_delay__p", "skipped_so_far__p")


def add_sameday(table: pl.DataFrame, lead_min: int) -> pl.DataFrame:
    asked = table.with_columns((pl.col("planned") - pl.duration(minutes=lead_min)).alias("t_ask"))
    return state_at(asked, passed_stops(table), "t_ask", "stop_rank", "planned").drop("t_ask")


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


def show(name: str, q, yb, refs) -> None:
    b = brier(q, yb)
    gains = " ".join(f"{100 * (1 - b / r):+9.1f} %" for r in refs)
    print(f"  {name:38s} {b:9.4f} {100 * ece(q, yb):5.1f}p {auc(q, yb):6.3f} {gains}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    args = ap.parse_args()
    table = booking_horizon(pl.read_parquet(args.data / "learning_table.parquet"))
    numeric = NUMERIC + SAMEDAY
    for first, last, train_end in folds(table):
        print(f"\n== test {first} -> {last} (train up to {train_end})")
        print(
            f"  {'model':38s} {'Brier>=5':>9s} {'ECE':>6s} {'AUC':>6s} {'vs B0':>11s} {'vs booking':>11s}"
        )
        refs = None
        for lead in LEADS:
            t = add_sameday(table, lead).with_columns(known_bucket())
            train = t.filter(pl.col("service_date") <= train_end)
            test = t.filter(pl.col("service_date").is_between(first, last))
            yb = (test["label"].to_numpy() != 0).astype(float)
            if refs is None:
                b0 = 1 - baseline.hierarchical(train, test)[:, 0]
                booking = 1 - fit_lightgbm(train, test)[0][:, 0]
                refs = (brier(b0, yb), brier(booking, yb))
                show("B0 (booking)", b0, yb, refs)
                show("LightGBM booking", booking, yb, refs)
            persist = 1 - baseline.hierarchical(train, test, levels=(("known_bucket",),))[:, 0]
            raw, calibrated = fit_with_calibration(train, test, numeric)
            show(f"persistence, {lead} min before", persist, yb, refs)
            show(f"LightGBM same day, {lead} min before", 1 - raw[:, 0], yb, refs)
            show(f"  + calibration, {lead} min before", calibrated, yb, refs)
            print(
                f"    (train already running at question time for {100 * test['has_known'].mean():.0f} %)"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
