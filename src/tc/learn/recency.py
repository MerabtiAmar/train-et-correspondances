"""Recency weights. The connection miss rate drifts over weeks (9.5 % of connections missed in
late November 2026, 6-8 % in early December), so rates and models learnt on the last 28 days
give recent days more weight: a day `HALF_LIFE_DAYS` older than the newest one counts half."""

from __future__ import annotations

import numpy as np
import polars as pl

HALF_LIFE_DAYS: float | None = 7.0


def recency_weights(df: pl.DataFrame, half_life: float | None = HALF_LIFE_DAYS) -> np.ndarray:
    """Weight of each row from its service_date: 1 for the newest day, halved every half_life
    days; all 1 when half_life is None."""
    if not half_life or df.height == 0:
        return np.ones(df.height)
    dates = df["service_date"].cast(pl.Date)
    age = (dates.max() - dates).dt.total_days().to_numpy().astype(float)
    return 0.5 ** (age / half_life)
