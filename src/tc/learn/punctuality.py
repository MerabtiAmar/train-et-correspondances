"""Punctuality of each train at each station it serves, published for the site (booking time).

Descriptive and calibrated on held-out days: the distribution of the delay classes of
table.CLASSES seen at that station over the archived days, recent days weighing more (half-life
HALF_LIFE days), shrunk level by level towards the same line at the same station, the line, the
brand and all trains (Dirichlet prior of ALPHA pseudo-observations per level). Shrinking through
the station rather than through the train (baseline.B0) halves the calibration error: delays build
up along a line, so the same station on the same line says more than the same train elsewhere
(docs/experiments/2026-12-11-train-punctuality.md).

Files (site/model/):
- punctuality.json: classes, window, fallback per train category, held-out scores;
- punctuality/<train number mod SHARDS>.json: {train: {uic: [n, p1, p2, p3, p4, p5]}}, p in per
  mille of the classes 5-15, 15-30, 30-60, >= 60 min and cancelled (on time, < 5 min, is the
  rest), n = passages observed. Every station of every train of the published timetables, the
  origin excepted (nobody arrives there);
- recent/<train number mod SHARDS>.json: {train: [v, ...]}, how the train ended each archived day
  from punctuality.json's recent.first on: minutes late at its terminus (>= 0), -1 cancelled, -2
  stopped before its terminus, null not seen (not running or not observed). Page per train
  (site/train.html) and the sitemap listing those pages (sitemap.xml at the site root).
"""

from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
import polars as pl

from tc.learn.metrics import brier, brier_multi, ece
from tc.learn.recency import recency_weights
from tc.learn.site_data import CAT_RE, COACH, TRAIN_RE
from tc.learn.table import CANCELLED, CLASSES, N_CLASSES, ROUTE_RE, booking_horizon

CHAIN: tuple[tuple[str, ...], ...] = (
    ("brand",),
    ("brand", "line"),
    ("brand", "line", "uic"),
    ("brand", "line", "uic", "train"),
)
ALPHA = 20.0
HALF_LIFE = 14.0
SHARDS = 64
HELD_OUT_DAYS = 4
COUNTS = [f"c{k}" for k in range(N_CLASSES)]
EVENTS = {"late_5": [1, 2, 3, 4, 5], "late_15": [2, 3, 4, 5], "cancelled": [5]}
FULL_DAY = 0.3  # a day with fewer runs than this share of the median day is partial (edges)
SITE_URL = os.environ.get("SITE_URL", "https://train-correspondances.merabtiamar91.workers.dev")


def history(table: pl.DataFrame) -> pl.DataFrame:
    """Stops of the published plan where a traveller can arrive (the origin excepted)."""
    return booking_horizon(table).filter(~pl.col("is_first"))


def align_lines(hist: pl.DataFrame, tg: pl.DataFrame) -> pl.DataFrame:
    """History under the line ids of the published timetables (targets).

    SNCF renews some line ids with the timetable (annual change of 2026-12-13): without this, the
    trains of those lines lose their history at the line and train levels until it builds up
    again, and get the brand average at every station. Each train still running takes its current
    line; the other trains of an old line take the line most of its running trains moved to.
    """
    if tg.height == 0 or hist.height == 0:
        return hist
    now = tg.group_by("brand", "train").agg(pl.col("line").mode().sort().first().alias("_new"))
    moved = (
        hist.select("brand", "line", "train")
        .unique()
        .join(now, on=["brand", "train"])
        .filter(pl.col("line") != pl.col("_new"))
        .group_by("brand", "line")
        .agg(pl.col("_new").mode().sort().first().alias("_map"))
    )
    return (
        hist.join(now, on=["brand", "train"], how="left")
        .join(moved, on=["brand", "line"], how="left")
        .with_columns(pl.coalesce("_new", "_map", "line").alias("line"))
        .drop("_new", "_map")
    )


def _counts(df: pl.DataFrame, keys: list[str]) -> pl.DataFrame:
    return df.group_by(keys).agg(
        ((pl.col("label") == k) * pl.col("_w")).sum().alias(f"c{k}") for k in range(N_CLASSES)
    )


def fit(hist: pl.DataFrame, half_life: float | None = HALF_LIFE) -> dict:
    """Weighted class counts per level of CHAIN, global prior and runs observed per stop."""
    h = hist.with_columns(pl.Series("_w", recency_weights(hist, half_life)))
    total = np.array([h.filter(pl.col("label") == k)["_w"].sum() for k in range(N_CLASSES)])
    return {
        "prior": total / max(total.sum(), 1e-12),
        "levels": [_counts(h, list(keys)) for keys in CHAIN],
        "n": h.group_by("train", "uic").agg(pl.len().cast(pl.Int64).alias("n")),
        "by_category": _counts(h, ["category"]),
    }


def predict(fitted: dict, targets: pl.DataFrame, depth: int = len(CHAIN)) -> np.ndarray:
    """Class probabilities of each target row (brand, line, uic, train), shrunk along CHAIN."""
    probs = np.tile(fitted["prior"], (targets.height, 1))
    idx = targets.with_row_index("_i")
    for keys, counts in list(zip(CHAIN, fitted["levels"], strict=True))[:depth]:
        joined = idx.select("_i", *keys).join(counts, on=list(keys), how="left").sort("_i")
        c = joined.select(COUNTS).fill_null(0.0).to_numpy()
        probs = (c + ALPHA * probs) / (c.sum(axis=1, keepdims=True) + ALPHA)
    return probs


def event_scores(p: np.ndarray, y: np.ndarray) -> dict:
    out = {}
    for name, classes in EVENTS.items():
        q, yb = p[:, classes].sum(axis=1), np.isin(y, classes).astype(float)
        out[name] = {
            "predicted": round(float(q.mean()), 4),
            "observed": round(float(yb.mean()), 4),
            "brier": round(brier(q, yb), 5),
            "ece": round(ece(q, yb), 4),
        }
    return out


def held_out(hist: pl.DataFrame, days: int = HELD_OUT_DAYS) -> dict:
    """Fit on all but the last `days` service days, score on those days."""
    all_days = sorted(hist["service_date"].unique().to_list())
    if len(all_days) <= days:
        return {}
    test_days = all_days[-days:]
    train = hist.filter(pl.col("service_date") < test_days[0])
    test = hist.filter(pl.col("service_date") >= test_days[0])
    fitted = fit(train)
    y = test["label"].to_numpy()
    p, line = predict(fitted, test), predict(fitted, test, depth=2)
    b, b_line = brier_multi(p, y), brier_multi(line, y)
    return {
        "days": [d.isoformat() for d in test_days],
        "stops": test.height,
        "brier_multi": round(b, 5),
        "brier_multi_line": round(b_line, 5),
        "gain_vs_line": round(1 - b / b_line, 4),
        "events": event_scores(p, y),
    }


def targets(static: Path, days: list[date]) -> pl.DataFrame:
    """(train, uic, brand, line, category) of every arrival stop of the trains of the published
    timetables of `days` (same trips as site_data.timetable: trains only, coaches left out)."""
    wanted = [d.strftime("%Y%m%d") for d in days]
    cal = pl.read_parquet(static / "calendar_dates.parquet")
    active = cal.filter(pl.col("date").is_in(wanted) & (pl.col("exception_type") == 1))
    trips = pl.read_parquet(static / "trips.parquet", columns=["trip_id", "service_id"]).filter(
        pl.col("service_id").is_in(active["service_id"].implode())
    )
    st = pl.read_parquet(
        static / "stop_times.parquet", columns=["trip_id", "stop_id", "stop_sequence"]
    ).join(trips.select("trip_id"), on="trip_id")
    st = (
        st.with_columns(
            pl.col("stop_id").str.extract(r"(\d{8})$", 1).alias("uic"),
            pl.col("stop_id").str.extract(CAT_RE, 1).fill_null("Train").alias("category"),
            pl.col("trip_id").str.extract(TRAIN_RE, 1).alias("train"),
            pl.col("trip_id").str.extract_groups(ROUTE_RE).alias("_r"),
        )
        .unnest("_r")
        .filter(pl.col("uic").is_not_null() & pl.col("train").is_not_null())
        .filter(~pl.col("category").str.starts_with(COACH[0]))
        .filter(~pl.col("category").str.starts_with(COACH[1]))
        .filter(pl.col("stop_sequence") > pl.col("stop_sequence").min().over("trip_id"))
    )
    return st.unique(["train", "uic"], keep="first", maintain_order=True).select(
        "train", "uic", "brand", "line", "category"
    )


def recent(table: pl.DataFrame) -> tuple[list[date], dict[str, list[int | None]]]:
    """Days and, per train, how it ended each day (see the module docstring for the codes).

    One run per train and day (the one with most stops when a number runs twice); partial days at
    the edges of the archive are left out.
    """
    hist = history(table)
    if hist.height == 0:
        return [], {}
    last = pl.col("planned").arg_max()
    runs = hist.group_by("service_date", "start_date", "trip_id", "train").agg(
        pl.len().alias("stops"),
        (pl.col("label") == CANCELLED).all().alias("all_cancelled"),
        pl.col("label").get(last).alias("last_label"),
        pl.col("delay_min").get(last).alias("last_delay"),
    )
    per_day = runs.group_by("service_date").len()
    full = per_day.filter(pl.col("len") >= FULL_DAY * per_day["len"].median())["service_date"]
    runs = runs.filter(pl.col("service_date").is_in(full.implode()))
    if runs.height == 0:
        return [], {}
    runs = runs.sort(["stops", "trip_id"], descending=[True, False]).unique(
        ["train", "service_date"], keep="first"
    )
    value = (
        pl.when(pl.col("all_cancelled"))
        .then(-1)
        .when(pl.col("last_label") == CANCELLED)
        .then(-2)
        .otherwise(pl.col("last_delay").clip(lower_bound=0).round(0))
        .cast(pl.Int32)
        .alias("v")
    )
    runs = runs.select("train", "service_date", value)
    first, end = runs["service_date"].min(), runs["service_date"].max()
    days = [first + timedelta(days=k) for k in range((end - first).days + 1)]
    out: dict[str, list[int | None]] = {}
    for train, day, v in runs.sort("train", "service_date").iter_rows():
        out.setdefault(train, [None] * len(days))[(day - first).days] = v
    return days, out


def sitemap(trains: list[str], base: str = SITE_URL) -> str:
    """sitemap.xml: the search page, the model monitoring page and one page per train."""
    pages = [f"{base}/", f"{base}/modeles"] + [f"{base}/train?n={t}" for t in trains]
    urls = "".join(f"<url><loc>{escape(u)}</loc></url>\n" for u in pages)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}</urlset>\n"
    )


def per_mille(p: np.ndarray) -> list[list[int]]:
    """Classes 1..5 in per mille, rounded so that class 0 (the rest) stays >= 0."""
    m = np.rint(p[:, 1:] * 1000).astype(int)
    return m.tolist()


def write(table: pl.DataFrame, static: Path | None, days: list[date], out: Path) -> dict[str, int]:
    """Write model/punctuality.json and its shards; returns file sizes in bytes."""
    hist = history(table)
    model_dir = out / "model"
    shard_dir = model_dir / "punctuality"
    recent_dir = model_dir / "recent"
    for folder in (shard_dir, recent_dir):
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("*.json"):
            old.unlink()
    tg = targets(static, days) if static is not None else None
    if tg is not None:
        hist = align_lines(hist, tg)
    fitted = fit(hist)
    shards: dict[int, dict] = {}
    if tg is not None:
        tg = tg.join(fitted["n"], on=["train", "uic"], how="left")
        tg = tg.with_columns(pl.col("n").fill_null(0))
        rows = per_mille(predict(fitted, tg))
        for (train, uic, n), r in zip(
            tg.select("train", "uic", "n").iter_rows(), rows, strict=True
        ):
            shards.setdefault(int(train) % SHARDS, {}).setdefault(train, {})[uic] = [n, *r]
    cat = fitted["by_category"].filter(pl.col("category").is_not_null())
    cat_p = cat.select(COUNTS).to_numpy()
    cat_p = cat_p / np.maximum(cat_p.sum(axis=1, keepdims=True), 1e-12)
    dates = hist["service_date"]
    recent_days, runs = recent(table)
    recent_shards: dict[int, dict] = {}
    for train, values in runs.items():
        recent_shards.setdefault(int(train) % SHARDS, {})[train] = values
    meta = {
        "about": "Punctuality of each train at each station (tc.learn.punctuality).",
        "classes": list(CLASSES),
        "window": [str(dates.min()), str(dates.max())] if hist.height else None,
        "half_life_days": HALF_LIFE,
        "shards": SHARDS,
        "by_category": dict(zip(cat["category"].to_list(), per_mille(cat_p), strict=True)),
        "held_out": held_out(hist),
        "recent": {"first": str(recent_days[0]), "days": len(recent_days)} if recent_days else None,
    }
    files = {"model/punctuality.json": meta}
    files |= {f"model/punctuality/{k}.json": v for k, v in sorted(shards.items())}
    files |= {f"model/recent/{k}.json": v for k, v in sorted(recent_shards.items())}
    sizes = {}
    for name, payload in files.items():
        path = out / name
        path.write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
        sizes[name] = path.stat().st_size
    trains = sorted({t for s in shards.values() for t in s} | set(runs), key=lambda t: (len(t), t))
    (out / "sitemap.xml").write_text(sitemap(trains), encoding="utf-8")
    sizes["sitemap.xml"] = (out / "sitemap.xml").stat().st_size
    return sizes
