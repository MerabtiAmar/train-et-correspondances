"""Isotonic calibration (pool-adjacent-violators), numpy only.

Fitted on predictions for a held-out day, it maps raw scores to observed frequencies while keeping
their order, which fixes over-confidence without changing the ranking (AUC).
"""

from __future__ import annotations

import numpy as np


class Isotonic:
    def __init__(self) -> None:
        self.x: np.ndarray = np.array([0.0, 1.0])
        self.y: np.ndarray = np.array([0.0, 1.0])

    def fit(
        self, scores: np.ndarray, outcomes: np.ndarray, weights: np.ndarray | None = None
    ) -> Isotonic:
        order = np.argsort(scores, kind="mergesort")
        xs, ys = np.asarray(scores, float)[order], np.asarray(outcomes, float)[order]
        ws = np.ones(len(xs)) if weights is None else np.asarray(weights, float)[order]
        # blocks: (sum of y, weight, sum of x); merged while their means are not increasing
        sum_y: list[float] = []
        weight: list[float] = []
        sum_x: list[float] = []
        for x, y, wt in zip(xs, ys, ws, strict=True):
            sum_y.append(wt * y)
            weight.append(wt)
            sum_x.append(wt * x)
            while len(sum_y) > 1 and sum_y[-2] * weight[-1] >= sum_y[-1] * weight[-2]:
                # pop first: `a[-2] += a.pop()` would resolve a[-2] before the list shrinks
                last_y, last_x, last_w = sum_y.pop(), sum_x.pop(), weight.pop()
                sum_y[-1] += last_y
                sum_x[-1] += last_x
                weight[-1] += last_w
        w = np.array(weight)
        self.x = np.array(sum_x) / w
        self.y = np.array(sum_y) / w
        return self

    def predict(self, scores: np.ndarray) -> np.ndarray:
        """Piecewise-linear between block centres, flat beyond the ends."""
        return np.interp(scores, self.x, self.y)
