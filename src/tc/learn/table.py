"""Learning table: one row per (train run, stop) with its realised outcome.

Input: a local copy of the published dataset (reduced day files, optionally static stop_times).
Outcome classes follow docs/PLAN.md. Features are only those known at booking time: no
real-time information leaks into them.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl

CLASSES = ("<5 min", "5-15", "15-30", "30-60", ">=60", "cancelled")
N_CLASSES = len(CLASSES)
CANCELLED = 5
KEY = ["start_date", "trip_id", "stop_id", "stop_sequence"]
RUN = ["start_date", "trip_id"]
RT_COLUMNS = [
    *KEY, "uic", "arrival_delay", "departure_delay", "arrival_time", "departure_time",
    "trip_schedule_relationship", "stop_schedule_relationship", "last_seen_ts",
]  # fmt: skip
# OCESN9896F1187_F:OUI:FR:Line::<uuid>::87751008:82001000:14:2349:20261212 (SNCF trains)
# OCEEA436129R5235_R:CTE:FR:Line::<uuid>::87313874:87296442:10:1210:20261204 (other operators)
# OCESN862508F (short ids, mostly trips added outside the published plan): train number only
TRAIN_RE = r"^OCE[A-Z]+?(\d+)"
ROUTE_RE = (
    r"^OCE[A-Z]+?\d+[A-Z][^:]*:(?P<brand>[^:]+):FR:Line::(?P<line>[^:]+)::"
    r"(?P<origin>\d+):(?P<dest>\d+):"
)
CATEGORICAL = ["train", "brand", "line", "origin", "dest", "uic", "category"]
NUMERIC = [
    "hour", "weekday", "is_weekend", "stop_rank", "n_stops", "frac", "is_first", "is_last",
    "min_from_origin", "run_minutes",
]  # fmt: skip
# Trips ADDED in real time are not in the published plan: unknown at booking time, so they are
# kept in the table (flag `is_added`) but excluded from booking-horizon evaluation.
PARIS = "Europe/Paris"


def load_reduced(root: Path) -> pl.DataFrame:
    files = sorted(Path(root).glob("reduced/date=*/day.parquet"))
    if not files:
        raise FileNotFoundError(f"no reduced/date=*/day.parquet under {root}")
    df = pl.concat([pl.read_parquet(f, columns=RT_COLUMNS) for f in files], how="vertical_relaxed")
    # A run crossing midnight sits in two collection days: keep its latest state.
    return df.sort("last_seen_ts").unique(subset=KEY, keep="last")


def load_static_times(root: Path) -> pl.DataFrame | None:
    """Planned seconds after the service day's midnight, per (trip_id, stop_id)."""
    files = sorted(Path(root).glob("static/date=*/stop_times.parquet"))
    if not files:
        return None
    cols = ["trip_id", "stop_id", "arrival_time", "departure_time"]
    st = pl.concat([pl.read_parquet(f, columns=cols) for f in files])  # oldest export first
    st = st.unique(subset=["trip_id", "stop_id"], keep="last")
    hms = pl.coalesce("arrival_time", "departure_time").str.split(":")
    secs = (
        hms.list.get(0).cast(pl.Int64) * 3600
        + hms.list.get(1).cast(pl.Int64) * 60
        + hms.list.get(2).cast(pl.Int64)
    )
    return st.select("trip_id", "stop_id", secs.alias("static_sec"))


def label_expr() -> pl.Expr:
    cancelled = (
        (pl.col("trip_schedule_relationship") == "CANCELED")
        | (pl.col("stop_schedule_relationship") == "SKIPPED")
    ).fill_null(False)
    delay = pl.coalesce("arrival_delay", "departure_delay")
    return (
        pl.when(cancelled)
        .then(CANCELLED)
        .when(delay.is_null())
        .then(None)
        .when(delay < 300)
        .then(0)
        .when(delay < 900)
        .then(1)
        .when(delay < 1800)
        .then(2)
        .when(delay < 3600)
        .then(3)
        .otherwise(4)
        .cast(pl.Int8)
    )


def build_table(root: Path) -> tuple[pl.DataFrame, dict[str, int]]:
    """Return the learning table and counts of rows dropped (and why)."""
    df = load_reduced(root)
    stats = {"rows_in": df.height}
    planned_rt = pl.coalesce(
        pl.col("arrival_time") - pl.duration(seconds=pl.col("arrival_delay")),
        pl.col("departure_time") - pl.duration(seconds=pl.col("departure_delay")),
    )
    df = df.with_columns(
        planned_rt.alias("planned"),
        pl.col("start_date").str.strptime(pl.Date, "%Y%m%d", strict=False).alias("service_date"),
        label_expr().alias("label"),
    )
    static = load_static_times(root)
    if static is not None:
        df = df.join(static, on=["trip_id", "stop_id"], how="left")
        midnight = (
            pl.col("service_date")
            .cast(pl.Datetime("ms"))
            .dt.replace_time_zone(PARIS, ambiguous="earliest", non_existent="null")
        )
        from_static = (midnight + pl.duration(seconds=pl.col("static_sec"))).dt.convert_time_zone(
            "UTC"
        )
        df = df.with_columns(pl.coalesce("planned", from_static).alias("planned"))
    stats["no_planned_time"] = df.filter(pl.col("planned").is_null()).height
    stats["no_outcome"] = df.filter(pl.col("label").is_null()).height
    df = df.filter(pl.col("planned").is_not_null() & pl.col("label").is_not_null())

    df = df.with_columns(
        pl.col("trip_id").str.extract(TRAIN_RE, 1).alias("train"),
        pl.col("trip_id").str.extract_groups(ROUTE_RE).alias("_t"),
    ).unnest("_t")
    df = df.with_columns(
        pl.coalesce(
            pl.col("stop_id").str.extract(r"^StopPoint:OCE(.*)-\d{8}$", 1), pl.col("brand")
        ).alias("category"),
        (pl.col("trip_schedule_relationship") == "ADDED").fill_null(False).alias("is_added"),
    )
    first = pl.col("planned").min().over(RUN)
    df = df.sort([*RUN, "planned"]).with_columns(
        (pl.col("planned").rank("ordinal").over(RUN).cast(pl.Int32) - 1).alias("stop_rank"),
        pl.len().over(RUN).cast(pl.Int32).alias("n_stops"),
        (pl.col("planned") - first).dt.total_minutes().alias("min_from_origin"),
        (pl.col("planned").max().over(RUN) - first).dt.total_minutes().alias("run_minutes"),
    )
    local = pl.col("planned").dt.convert_time_zone(PARIS)
    df = df.with_columns(
        (local.dt.hour() + local.dt.minute() / 60).alias("hour"),
        local.dt.weekday().alias("weekday"),
        (local.dt.weekday() >= 6).alias("is_weekend"),
        (pl.col("stop_rank") / pl.max_horizontal(pl.col("n_stops") - 1, 1)).alias("frac"),
        (pl.col("stop_rank") == 0).alias("is_first"),
        (pl.col("stop_rank") == pl.col("n_stops") - 1).alias("is_last"),
        (pl.coalesce("arrival_delay", "departure_delay") / 60).alias("delay_min"),
        (pl.col("arrival_delay") / 60).alias("arr_delay_min"),
        (pl.col("departure_delay") / 60).alias("dep_delay_min"),
        pl.coalesce(
            pl.col("arrival_time") - pl.duration(seconds=pl.col("arrival_delay")), "planned"
        ).alias("planned_arr"),
        pl.coalesce(
            pl.col("departure_time") - pl.duration(seconds=pl.col("departure_delay")), "planned"
        ).alias("planned_dep"),
    )
    keep = [
        "service_date", "start_date", "trip_id", "stop_id", "planned", "label", "delay_min",
        "arr_delay_min", "dep_delay_min", "planned_arr", "planned_dep",
    ]  # fmt: skip
    stats["rows_out"] = df.height
    return df.select(*keep, *CATEGORICAL, *NUMERIC, "is_added"), stats


def booking_horizon(table: pl.DataFrame) -> pl.DataFrame:
    """Rows a traveller could see when booking: trips of the published plan only.

    Excluded: trips ADDED in real time, and trips with a short id (no line / origin / destination):
    those ids only exist once the trip has been modified, and 90 %+ of them end late or cancelled,
    so their id format alone would leak the outcome.
    """
    return table.filter(~pl.col("is_added") & pl.col("brand").is_not_null())
