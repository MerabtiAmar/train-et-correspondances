"""Baselines from docs/PLAN.md.

B0: historical class frequencies of each train, shrunk towards its line, its brand and the global
distribution (Dirichlet prior with `alpha` pseudo-observations at each level). A train never seen
in training falls back to its line, and so on.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from tc.learn.table import N_CLASSES

LEVELS: tuple[tuple[str, ...], ...] = (
    ("brand",),
    ("brand", "line"),
    ("brand", "line", "train"),
    ("brand", "line", "train", "uic"),
)


def prior(train: pl.DataFrame, label: str = "label", n_classes: int = N_CLASSES) -> np.ndarray:
    counts = np.bincount(train[label].to_numpy(), minlength=n_classes).astype(float)
    return counts / counts.sum()


def constant(
    train: pl.DataFrame, test: pl.DataFrame, label: str = "label", n_classes: int = N_CLASSES
) -> np.ndarray:
    return np.tile(prior(train, label, n_classes), (test.height, 1))


def hierarchical(
    train: pl.DataFrame,
    test: pl.DataFrame,
    levels: tuple[tuple[str, ...], ...] = LEVELS,
    alpha: float = 20.0,
    label: str = "label",
    n_classes: int = N_CLASSES,
) -> np.ndarray:
    """Class distribution per key, shrunk level by level towards the coarser one.
    `label` must hold integer classes 0..n_classes-1."""
    probs = constant(train, test, label, n_classes)
    cols = [f"c{k}" for k in range(n_classes)]
    indexed = test.with_row_index("_i")
    for keys in levels:
        counts = train.group_by(keys).agg(
            (pl.col(label) == k).sum().cast(pl.Float64).alias(f"c{k}") for k in range(n_classes)
        )
        joined = indexed.select("_i", *keys).join(counts, on=list(keys), how="left").sort("_i")
        c = joined.select(cols).fill_null(0.0).to_numpy()
        probs = (c + alpha * probs) / (c.sum(axis=1, keepdims=True) + alpha)
    return probs
