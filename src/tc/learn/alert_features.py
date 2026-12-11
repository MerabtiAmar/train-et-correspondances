"""Features from SNCF service alerts known at a question time (same-day information: no alert is
published 24 h or more before its train leaves, docs/experiments/2026-12-11-alerts.md).

Text processing (rule-based NLP, mirrored by site/app/alerts.mjs so the browser computes the same
features from the live feed):
1. text = header + description, HTML tags removed, lower case;
2. kind = first of KINDS whose keyword pattern matches (cancellation before strike, works, bus
   replacement, route change, delay, incident, information);
3. announced delay = largest "N min" in an alert that speaks of a delay ("des retards de 15 à 30
   minutes" -> 30), capped at 180.
An alert is known at time T if it was in the feed then: first seen <= T <= last seen + 5 min.
Per connection and train (A arriving, B leaving): cancellation announced, delay announced, other
disruption (strike, works, bus, route change, incident), any alert, largest announced delay.
"""

from __future__ import annotations

import polars as pl

PARIS = "Europe/Paris"
KINDS = [  # same patterns and order as site/app/alerts.mjs ALERT_KINDS
    ("suppression", r"supprim|ne circule pas|n'est pas assur|ne sera pas assur|annul"
                    r"|ne pourra pas circuler|ne permet pas d'assurer"),
    ("greve", r"grève|greve|mouvement social"),
    ("travaux", r"travaux|chantier"),
    ("car", r"autocar|\bcars?\b|bus de substitution|remplac[ée] par"),
    ("parcours", r"terminus|gare d'origine|limit[ée]+ (?:à|a) |ne desservira|ne dessert"
                 r"|desserte|arrêt .{0,20}supprim|modifi"),
    ("retard", r"retard"),
    ("incident", r"incident|panne|défaillance|accident|obstacle|intempér|personne|heurt"
                 r"|malaise|signalisation|ralenti|sécurité"),
    ("info", r"places|voiture|rame|composition|hors-quai|accès|affluence|réservation"),
]  # fmt: skip
OTHER_KINDS = ["greve", "travaux", "car", "parcours", "incident"]
DELAY_NUMBER = r"(\d{1,3})\s?(?:minutes?|mn|min)\b"
MAX_DELAY = 180
GRACE_S = 300  # the collector polls every 2 min: an alert last seen at T was there until ~T + 2 min
SIDES = ("a", "b")
FEATURES = [
    f"alert_{k}_{s}" for s in SIDES for k in ("cancel", "delay", "other", "any", "delay_min")
]


def alert_text() -> pl.Expr:
    description = pl.col("description_text").fill_null("").str.replace_all(r"<[^>]+>", " ")
    return (pl.col("header_text").fill_null("") + " " + description).str.to_lowercase()


def alert_table(alerts: pl.DataFrame, start_date_type: pl.DataType = pl.Utf8) -> pl.DataFrame:
    """One row per (alert, train): service day, train number, kind, announced delay, presence."""
    kind = pl.lit("autre")
    for name, rx in reversed(KINDS):
        kind = pl.when(pl.col("text").str.contains(rx)).then(pl.lit(name)).otherwise(kind)
    numbers = (
        pl.col("text")
        .str.extract_all(DELAY_NUMBER)
        .list.eval(pl.element().str.extract(r"(\d+)", 1).cast(pl.Int64))
    )
    delay = (
        pl.when(pl.col("kind") == "retard")
        .then(numbers.list.max().clip(upper_bound=MAX_DELAY))
        .otherwise(None)
    )
    day = (
        pl.coalesce(
            pl.col("active_periods").list.first().struct.field("start"), pl.col("first_seen_ts")
        )
        .dt.convert_time_zone(PARIS)
        .dt.date()
    )
    start_date = (
        day.dt.strftime("%Y%m%d") if start_date_type == pl.Utf8 else day.cast(start_date_type)
    )
    return (
        alerts.with_columns(alert_text().alias("text"))
        .with_columns(kind.alias("kind"), start_date.alias("start_date"))
        .with_columns(delay.alias("delay_min"))
        .explode("informed_entities")
        .with_columns(
            pl.col("informed_entities").struct.field("trip_id")
            .str.extract(r"^OCE[A-Z]+?(\d+)", 1).alias("train")
        )
        .filter(pl.col("train").is_not_null())
        .select("alert_id", "start_date", "train", "kind", "delay_min",
                "first_seen_ts", "last_seen_ts")
        # one row per daily archive version (an alert seen across midnight keeps both periods)
        .unique(["alert_id", "start_date", "train", "first_seen_ts"], maintain_order=True)
    )  # fmt: skip


def flag(condition: pl.Expr) -> pl.Expr:
    return condition.any().cast(pl.Float64)


def known_at(pairs: pl.DataFrame, table: pl.DataFrame, t_col: str) -> pl.DataFrame:
    """`pairs` + FEATURES: alerts on train A and on train B present in the feed at `t_col`."""
    p = pairs.with_row_index("_pid")
    out = p
    for side, train, date in (("a", "train", "start_date"), ("b", "train_b", "start_date_b")):
        j = (
            p.select("_pid", pl.col(train).alias("train"), pl.col(date).alias("start_date"),
                     pl.col(t_col).alias("_t"))
            .join(table, on=["start_date", "train"], how="inner")
            .filter(
                (pl.col("first_seen_ts") <= pl.col("_t"))
                & (pl.col("_t") <= pl.col("last_seen_ts") + pl.duration(seconds=GRACE_S))
            )
            .group_by("_pid")
            .agg(
                flag(pl.col("kind") == "suppression").alias(f"alert_cancel_{side}"),
                flag(pl.col("kind") == "retard").alias(f"alert_delay_{side}"),
                flag(pl.col("kind").is_in(OTHER_KINDS)).alias(f"alert_other_{side}"),
                pl.lit(1.0).alias(f"alert_any_{side}"),
                pl.col("delay_min").max().cast(pl.Float64).alias(f"alert_delay_min_{side}"),
            )
        )  # fmt: skip
        out = out.join(j, on="_pid", how="left")
    flags = [c for c in FEATURES if not c.startswith("alert_delay_min")]
    return out.with_columns(pl.col(c).fill_null(0.0) for c in flags).drop("_pid")
