"""Data files the site needs besides the model (written by the nightly job).

- geo/stations.json: {uic: [name, lat, lon]}
- geo/timetable-YYYYMMDD.json: planned trains of one service day (published plan, trains only),
  compact: {"date", "stations": [uic, ...], "cats": [category, ...],
  "trips": [[train number, category index, [station index, arrival min, departure min, ...]], ...]}
  Minutes count from the service day's midnight (Paris) and may exceed 1440; -1 = none.
- model/connection_rates.json: observed miss rate per arriving category and planned gap
  (booking-time risk of a connection too far ahead for the live model).
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import polars as pl

from tc.learn.connections import GAP_MAX, GAP_MIN
from tc.learn.recency import HALF_LIFE_DAYS, recency_weights

TRAIN_RE = r"^OCE[A-Z]+?(\d+)"
CAT_RE = r"^StopPoint:OCE(.*)-\d{8}$"
COACH = ("Car", "Navette")


def latest_static(root: Path) -> Path | None:
    folders = sorted(
        p for p in Path(root).glob("static/date=*") if (p / "stop_times.parquet").exists()
    )
    return folders[-1] if folders else None


def stations(static: Path) -> dict[str, list]:
    stops = pl.read_parquet(static / "stops.parquet")
    cols = [c for c in ("stop_id", "stop_name", "stop_lat", "stop_lon") if c in stops.columns]
    s = stops.select(cols).with_columns(pl.col("stop_id").str.extract(r"(\d{8})$", 1).alias("uic"))
    s = s.filter(pl.col("uic").is_not_null()).unique("uic", keep="first").sort("uic")
    out = {}
    for r in s.iter_rows(named=True):
        lat = float(r["stop_lat"]) if r.get("stop_lat") not in (None, "") else None
        lon = float(r["stop_lon"]) if r.get("stop_lon") not in (None, "") else None
        out[r["uic"]] = [
            r["stop_name"],
            None if lat is None else round(lat, 5),
            None if lon is None else round(lon, 5),
        ]
    return out


def to_minutes(col: str) -> pl.Expr:
    hms = pl.col(col).str.split(":")
    return (hms.list.get(0).cast(pl.Int32) * 60 + hms.list.get(1).cast(pl.Int32)).fill_null(-1)


def timetable(static: Path, day: date) -> dict:
    """Trains of the published plan running on `day` (SNCF GTFS uses calendar_dates only)."""
    cal = pl.read_parquet(static / "calendar_dates.parquet")
    active = cal.filter(
        (pl.col("date") == day.strftime("%Y%m%d")) & (pl.col("exception_type") == 1)
    )["service_id"]
    trips = pl.read_parquet(static / "trips.parquet", columns=["trip_id", "service_id"]).filter(
        pl.col("service_id").is_in(active.implode())
    )
    st = pl.read_parquet(
        static / "stop_times.parquet",
        columns=["trip_id", "stop_id", "stop_sequence", "arrival_time", "departure_time"],
    ).join(trips.select("trip_id"), on="trip_id")
    st = st.with_columns(
        pl.col("stop_id").str.extract(r"(\d{8})$", 1).alias("uic"),
        pl.col("stop_id").str.extract(CAT_RE, 1).alias("category"),
        pl.col("trip_id").str.extract(TRAIN_RE, 1).alias("train"),
        to_minutes("arrival_time").alias("arr"),
        to_minutes("departure_time").alias("dep"),
    ).filter(pl.col("uic").is_not_null() & pl.col("train").is_not_null())
    st = st.sort("trip_id", "stop_sequence")
    first = st.group_by("trip_id", maintain_order=True).agg(
        pl.col("train").first(),
        pl.col("category").first(),
        pl.col("uic"),
        pl.col("arr"),
        pl.col("dep"),
    )
    first = first.filter(
        ~pl.col("category").fill_null("").str.starts_with(COACH[0])
        & ~pl.col("category").fill_null("").str.starts_with(COACH[1])
        & (pl.col("uic").list.len() >= 2)
    )
    uics = sorted({u for us in first["uic"].to_list() for u in us})
    cats = sorted({c or "Train" for c in first["category"].to_list()})
    ui, ci = {u: i for i, u in enumerate(uics)}, {c: i for i, c in enumerate(cats)}
    rows = []
    for r in first.iter_rows(named=True):
        flat = []
        for u, a, d in zip(r["uic"], r["arr"], r["dep"], strict=True):
            flat += [ui[u], a, d]
        rows.append([r["train"], ci[r["category"] or "Train"], flat])
    return {"date": day.strftime("%Y%m%d"), "stations": uics, "cats": cats, "trips": rows}


def connection_rates(
    all_pairs: pl.DataFrame, alpha: float = 50.0, half_life: float | None = HALF_LIFE_DAYS
) -> dict:
    """Miss rate per (arriving category, planned gap in minutes), shrunk to the gap's rate;
    recent days weigh more (tc.learn.recency)."""
    p = all_pairs.with_columns(
        pl.col("gap").round().cast(pl.Int32).alias("g"),
        pl.Series("_w", recency_weights(all_pairs, half_life)),
        (~pl.col("held")).cast(pl.Float64).alias("_miss"),
    )
    weighted = ((pl.col("_miss") * pl.col("_w")).sum() / pl.col("_w").sum()).alias("rate")
    overall = p.group_by("g").agg(weighted)
    per = p.group_by("category", "g").agg(
        (pl.col("_miss") * pl.col("_w")).sum().alias("m"), pl.col("_w").sum().alias("w"),
        pl.len().alias("n"),
    )  # fmt: skip
    per = per.join(overall, on="g").with_columns(
        ((pl.col("m") + alpha * pl.col("rate")) / (pl.col("w") + alpha)).round(4).alias("r")
    )
    gaps = list(range(GAP_MIN, GAP_MAX + 1))
    base = dict(zip(overall["g"].to_list(), overall["rate"].round(4).to_list(), strict=True))
    table = {"*": [base.get(g) for g in gaps]}
    for cat, sub in per.filter(pl.col("n") >= 200).group_by("category"):
        d = dict(zip(sub["g"].to_list(), sub["r"].to_list(), strict=True))
        table[cat[0]] = [d.get(g, base.get(g)) for g in gaps]
    return {"gaps": gaps, "transfer_min": 3, "rates": table}


def write_all(root: Path, out: Path, days: list[date], all_pairs: pl.DataFrame) -> dict[str, int]:
    """Write every site data file; returns their sizes in bytes."""
    static = latest_static(root)
    (out / "geo").mkdir(parents=True, exist_ok=True)
    (out / "model").mkdir(parents=True, exist_ok=True)
    files = {}
    if static is not None:
        files["geo/stations.json"] = stations(static)
        for old in (out / "geo").glob("timetable-*.json"):
            old.unlink()
        for d in days:
            files[f"geo/timetable-{d.strftime('%Y%m%d')}.json"] = timetable(static, d)
    files["model/connection_rates.json"] = connection_rates(all_pairs)
    sizes = {}
    for name, payload in files.items():
        path = out / name
        path.write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
        sizes[name] = path.stat().st_size
    return sizes
