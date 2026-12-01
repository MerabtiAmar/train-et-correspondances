"""Probability metrics. The plan's gate: Brier >= 10 % better than B0 and ECE <= 3 points."""

from __future__ import annotations

import numpy as np


def brier_multi(p: np.ndarray, y: np.ndarray) -> float:
    onehot = np.zeros_like(p)
    onehot[np.arange(len(y)), y] = 1.0
    return float(np.mean(np.sum((p - onehot) ** 2, axis=1)))


def log_loss(p: np.ndarray, y: np.ndarray) -> float:
    return float(-np.mean(np.log(np.clip(p[np.arange(len(y)), y], 1e-15, 1.0))))


def brier(q: np.ndarray, yb: np.ndarray) -> float:
    return float(np.mean((q - yb) ** 2))


def ece(q: np.ndarray, yb: np.ndarray, bins: int = 10) -> float:
    """Expected calibration error with equal-width bins, weighted by bin size."""
    idx = np.clip((q * bins).astype(int), 0, bins - 1)
    total = 0.0
    for b in range(bins):
        mask = idx == b
        if mask.any():
            total += mask.mean() * abs(q[mask].mean() - yb[mask].mean())
    return float(total)


def auc(q: np.ndarray, yb: np.ndarray) -> float:
    """Area under the ROC curve (Mann-Whitney), ties get their average rank."""
    _, inverse, counts = np.unique(q, return_inverse=True, return_counts=True)
    ranks = (np.cumsum(counts) - (counts - 1) / 2.0)[inverse]
    pos = yb.astype(bool)
    n1, n0 = pos.sum(), (~pos).sum()
    if n1 == 0 or n0 == 0:
        return float("nan")
    return float((ranks[pos].sum() - n1 * (n1 + 1) / 2.0) / (n1 * n0))


def calibration_table(
    q: np.ndarray, yb: np.ndarray, bins: int = 10
) -> list[tuple[float, float, int]]:
    """(mean predicted, observed frequency, count) per non-empty bin."""
    idx = np.clip((q * bins).astype(int), 0, bins - 1)
    out = []
    for b in range(bins):
        mask = idx == b
        if mask.any():
            out.append((float(q[mask].mean()), float(yb[mask].mean()), int(mask.sum())))
    return out
