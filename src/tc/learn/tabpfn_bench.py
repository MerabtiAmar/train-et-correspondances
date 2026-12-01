"""Benchmark TabPFN-3 against LightGBM and B0 on the last test window (booking horizon).

    uv run --group bench python -m tc.learn.tabpfn_bench --data <dir with learning_table.parquet>

TabPFN-3 runs on CPU with at most 5 000 context rows, so it sees a random sample of the training
window. To be fair, it also gets each train's history as features (B0 class probabilities),
computed only on days BEFORE the context rows (no row sees its own outcome). All models are scored
on the same random test sample. TabPFN-3 weights are under a NON-COMMERCIAL licence: benchmark
only, see docs/decisions/0006-first-model-lightgbm.md.
"""

from __future__ import annotations

import argparse
import time
from datetime import timedelta
from pathlib import Path

import lightgbm as lgb
import numpy as np
import polars as pl

from tc.learn import baseline
from tc.learn.evaluate import PARAMS, fit_lightgbm, folds, scores
from tc.learn.table import N_CLASSES, NUMERIC, booking_horizon

CONTEXT_DAYS = 3
HIST = [f"hist_p{k}" for k in range(N_CLASSES)]
LOW_CARD = ["brand", "category"]


def with_history(history: pl.DataFrame, rows: pl.DataFrame) -> pl.DataFrame:
    p = baseline.hierarchical(history, rows)
    return rows.with_columns(pl.Series(name, p[:, k]) for k, name in enumerate(HIST))


def matrix(df: pl.DataFrame, vocab: dict[str, dict[str, float]]) -> np.ndarray:
    cols = [
        df[c].replace_strict(vocab[c], default=None, return_dtype=pl.Float64).to_numpy()
        for c in LOW_CARD
    ]
    cols += [df[c].cast(pl.Float64).to_numpy() for c in NUMERIC + HIST]
    return np.column_stack(cols)


def full_proba(model, x: np.ndarray) -> np.ndarray:
    """predict_proba restricted to classes seen in context -> all N_CLASSES columns."""
    p = np.zeros((len(x), N_CLASSES))
    p[:, np.asarray(model.classes_, dtype=int)] = model.predict_proba(x)
    p = np.clip(p, 1e-6, None)
    return p / p.sum(axis=1, keepdims=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--context", type=int, default=5000)
    ap.add_argument("--test", type=int, default=5000)
    ap.add_argument("--version", default="v3")
    args = ap.parse_args()
    from tabpfn import TabPFNClassifier
    from tabpfn.constants import ModelVersion

    table = booking_horizon(pl.read_parquet(args.data / "learning_table.parquet"))
    first, last, train_end = folds(table)[-1]
    train = table.filter(pl.col("service_date") <= train_end)
    test = table.filter(pl.col("service_date").is_between(first, last)).sample(args.test, seed=0)
    ctx_start = train_end - timedelta(days=CONTEXT_DAYS - 1)
    history = train.filter(pl.col("service_date") < ctx_start)
    context = train.filter(pl.col("service_date") >= ctx_start).sample(args.context, seed=0)
    context, test_h = with_history(history, context), with_history(train, test)
    vocab = {
        c: {v: float(i) for i, v in enumerate(train[c].drop_nulls().unique().to_list())}
        for c in LOW_CARD
    }
    x_ctx, x_test, y_ctx, y = (
        matrix(context, vocab),
        matrix(test_h, vocab),
        context["label"].to_numpy(),
        test["label"].to_numpy(),
    )
    print(
        f"test window {first} -> {last}: {len(y)} sampled rows;"
        f" context {len(y_ctx)} rows from {ctx_start}"
        f" -> {train_end}; history {history.height} rows"
    )

    preds, secs = {}, {}
    t = time.perf_counter()
    preds["B0 train history"] = baseline.hierarchical(train, test)
    t, secs["B0 train history"] = time.perf_counter(), time.perf_counter() - t
    preds["LightGBM full train"], _ = fit_lightgbm(train, test)
    t, secs["LightGBM full train"] = time.perf_counter(), time.perf_counter() - t
    # Settings suited to 5 000 rows (the full-data ones overfit badly on such a small sample).
    small_params = {**PARAMS, "num_leaves": 15, "min_data_in_leaf": 50, "learning_rate": 0.05}
    small = lgb.train(small_params, lgb.Dataset(x_ctx, y_ctx, categorical_feature=[0, 1]), 150)
    preds[f"LightGBM {len(y_ctx)} rows"] = small.predict(x_test)
    t, secs[f"LightGBM {len(y_ctx)} rows"] = time.perf_counter(), time.perf_counter() - t
    clf = TabPFNClassifier.create_default_for_version(ModelVersion(args.version))
    clf.fit(x_ctx, y_ctx)
    preds[f"TabPFN-{args.version[1:]} {len(y_ctx)} rows"] = full_proba(clf, x_test)
    secs[f"TabPFN-{args.version[1:]} {len(y_ctx)} rows"] = time.perf_counter() - t

    ref = scores(preds["B0 train history"], y)["brier_late"]
    print(
        f"  {'model':24s} {'Brier6':>7s} {'logloss':>8s} {'Brier>=5':>9s}"
        f" {'ECE':>6s} {'AUC':>6s} {'vs B0':>7s} {'time':>7s}"
    )
    for name, p in preds.items():
        r = scores(p, y)
        print(
            f"  {name:24s} {r['brier_multi']:7.4f} {r['log_loss']:8.4f} {r['brier_late']:9.4f}"
            f" {100 * r['ece_late']:5.1f}p {r['auc_late']:6.3f}"
            f" {100 * (1 - r['brier_late'] / ref):+6.1f} % {secs[name]:6.0f}s"
        )
    # Paired bootstrap of the Brier difference (late >= 5 or cancelled) between two models.
    yb = (y != 0).astype(float)
    err = {name: (1.0 - p[:, 0] - yb) ** 2 for name, p in preds.items()}
    tab = f"TabPFN-{args.version[1:]} {len(y_ctx)} rows"
    rng = np.random.default_rng(0)
    idx = rng.integers(0, len(y), size=(2000, len(y)))
    for other in ("LightGBM full train", "B0 train history"):
        diff = err[other] - err[tab]  # > 0: TabPFN better
        boot = diff[idx].mean(axis=1)
        lo, hi = np.percentile(boot, [2.5, 97.5])
        print(
            f"  {tab} vs {other}: Brier gain {diff.mean():+.4f} (95 % CI {lo:+.4f} .. {hi:+.4f}),"
            f" TabPFN better in {100 * (boot > 0).mean():.0f} % of resamples"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
