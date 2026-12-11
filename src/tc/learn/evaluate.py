"""Rolling-origin evaluation of booking-horizon predictions (no real-time information).

    uv run python -m tc.learn.evaluate --data <dir> [--download --repo <user/dataset>]

Builds the learning table from a local copy of the published dataset, then for each fold trains
on all earlier service days and tests on the next window: constant baseline, B0 (hierarchical
train history), LightGBM multiclass. The binary event reported is "late >= 5 min or cancelled".
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

import lightgbm as lgb
import numpy as np
import polars as pl

from tc.learn import baseline, metrics
from tc.learn.calibration import Isotonic
from tc.learn.table import (
    CATEGORICAL,
    CLASSES,
    N_CLASSES,
    NUMERIC,
    booking_horizon,
    build_table,
)

TEST_DAYS = 4
N_FOLDS = 2
PARAMS = {
    "objective": "multiclass",
    "num_class": N_CLASSES,
    "learning_rate": 0.1,
    "num_leaves": 63,
    "min_data_in_leaf": 200,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 1.0,
    "cat_smooth": 20,
    "cat_l2": 10,
    "max_cat_threshold": 64,
    "verbose": -1,
    "seed": 0,
}


def download(dest: Path, repo: str, static_every: int = 7) -> None:
    from huggingface_hub import HfApi, snapshot_download

    files = HfApi().list_repo_files(repo, repo_type="dataset")
    statics = sorted(
        f for f in files if f.startswith("static/") and f.endswith("stop_times.parquet")
    )
    picked = statics[::static_every] + statics[-1:]
    snapshot_download(
        repo, repo_type="dataset", local_dir=dest, allow_patterns=["reduced/*", *picked]
    )


def folds(table: pl.DataFrame) -> list[tuple[date, date, date]]:
    """(first test day, last test day, last train day) for the last N_FOLDS windows.
    Days with under 30 % of the median volume (partial first/last day) are not tested."""
    per_day = table.group_by("service_date").len().sort("service_date")
    full = per_day.filter(pl.col("len") >= 0.3 * per_day["len"].median())["service_date"].to_list()
    out = []
    for k in range(N_FOLDS, 0, -1):
        window = full[len(full) - k * TEST_DAYS : len(full) - (k - 1) * TEST_DAYS]
        out.append((window[0], window[-1], window[0].fromordinal(window[0].toordinal() - 1)))
    return out


def encode(
    train: pl.DataFrame, others: list[pl.DataFrame], numeric: list[str] = NUMERIC
) -> list[np.ndarray]:
    """Feature matrices; categories coded from the training vocabulary, unseen ones = NaN."""
    mats = [[] for _ in range(1 + len(others))]
    for col in CATEGORICAL:
        vocab = train[col].drop_nulls().unique().to_list()
        mapping = {v: float(i) for i, v in enumerate(vocab)}
        for m, df in zip(mats, [train, *others], strict=True):
            m.append(
                df[col].replace_strict(mapping, default=None, return_dtype=pl.Float64).to_numpy()
            )
    for col in numeric:
        for m, df in zip(mats, [train, *others], strict=True):
            m.append(df[col].cast(pl.Float64).to_numpy())
    return [np.column_stack(m) for m in mats]


def fit_lightgbm(
    train: pl.DataFrame, test: pl.DataFrame, numeric: list[str] = NUMERIC
) -> tuple[np.ndarray, lgb.Booster]:
    last = train["service_date"].max()
    fit, valid = (
        train.filter(pl.col("service_date") < last),
        train.filter(pl.col("service_date") == last),
    )
    x_fit, x_valid = encode(fit, [valid], numeric)
    cats = list(range(len(CATEGORICAL)))
    d_fit = lgb.Dataset(x_fit, fit["label"].to_numpy(), categorical_feature=cats)
    d_valid = lgb.Dataset(x_valid, valid["label"].to_numpy(), reference=d_fit)
    probe = lgb.train(
        PARAMS, d_fit, 600, valid_sets=[d_valid], callbacks=[lgb.early_stopping(30, verbose=False)]
    )
    # Refit on the whole training window with the number of rounds found above.
    x_all, x_test = encode(train, [test], numeric)
    d_all = lgb.Dataset(x_all, train["label"].to_numpy(), categorical_feature=cats)
    model = lgb.train(PARAMS, d_all, max(probe.best_iteration, 10))
    return model.predict(x_test), model


CALIBRATION_GROUPS = 3
ISOTONIC_SAMPLE = 300_000


def day_groups(train: pl.DataFrame, n: int = CALIBRATION_GROUPS) -> np.ndarray:
    """Group id per row: training days dealt round-robin into n groups (weekdays and weekend
    days end up mixed in every group)."""
    days = sorted(train["service_date"].unique().to_list())
    group_of = {d: i % n for i, d in enumerate(days)}
    return train["service_date"].replace_strict(group_of, return_dtype=pl.Int32).to_numpy()


def fit_isotonic(
    scores: np.ndarray, outcomes: np.ndarray, seed: int = 0, weights: np.ndarray | None = None
) -> Isotonic:
    if len(scores) > ISOTONIC_SAMPLE:
        keep = np.random.default_rng(seed).choice(len(scores), ISOTONIC_SAMPLE, replace=False)
        scores, outcomes = scores[keep], outcomes[keep]
        weights = None if weights is None else weights[keep]
    return Isotonic().fit(scores, outcomes, weights)


def fit_with_calibration(
    train: pl.DataFrame, test: pl.DataFrame, numeric: list[str] = NUMERIC
) -> tuple[np.ndarray, np.ndarray]:
    """Cross-fitted calibration of the event "late >= 5 or cancelled".

    Training days are split into groups; each group is predicted by a model that never saw it
    (out-of-fold scores), the isotonic map is learnt on all those scores (a mix of weekdays and
    weekend days), then a final model trained on every day predicts the test rows.
    Returns (raw class probabilities, calibrated event probability)."""
    cats = list(range(len(CATEGORICAL)))
    groups = day_groups(train)
    oof = np.empty(train.height)
    rounds = []
    for g in range(CALIBRATION_GROUPS):
        fit, hold = train.filter(groups != g), train.filter(groups == g)
        x_fit, x_hold = encode(fit, [hold], numeric)
        d_fit = lgb.Dataset(x_fit, fit["label"].to_numpy(), categorical_feature=cats)
        d_hold = lgb.Dataset(x_hold, hold["label"].to_numpy(), reference=d_fit)
        model = lgb.train(
            PARAMS, d_fit, 600, valid_sets=[d_hold],
            callbacks=[lgb.early_stopping(30, verbose=False)],
        )  # fmt: skip
        oof[groups == g] = 1.0 - model.predict(x_hold)[:, 0]
        rounds.append(model.best_iteration)
    iso = fit_isotonic(oof, (train["label"].to_numpy() != 0).astype(float))
    x_all, x_test = encode(train, [test], numeric)
    d_all = lgb.Dataset(x_all, train["label"].to_numpy(), categorical_feature=cats)
    final = lgb.train(PARAMS, d_all, max(int(np.mean(rounds)), 10))
    p_test = final.predict(x_test)
    return p_test, iso.predict(1.0 - p_test[:, 0])


def scores(p: np.ndarray, y: np.ndarray) -> dict[str, float]:
    q, yb = 1.0 - p[:, 0], (y != 0).astype(float)
    return {
        "brier_multi": metrics.brier_multi(p, y),
        "log_loss": metrics.log_loss(p, y),
        "brier_late": metrics.brier(q, yb),
        "ece_late": metrics.ece(q, yb),
        "auc_late": metrics.auc(q, yb),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--repo", default="")
    args = ap.parse_args()
    if args.download:
        from tc.common.config import Settings

        repo = args.repo or Settings().hf_repo
        if not repo:
            raise SystemExit("--repo (or HF_REPO) is required with --download")
        download(args.data, repo)

    table, stats = build_table(args.data)
    table.write_parquet(args.data / "learning_table.parquet")
    kept = booking_horizon(table)
    stats["not_in_published_plan"] = table.height - kept.height
    table = kept
    dist = np.bincount(table["label"].to_numpy(), minlength=N_CLASSES) / table.height
    print(
        f"table: {table.height} rows, {table['trip_id'].n_unique()} trips, "
        f"{table['service_date'].n_unique()} service days; dropped {stats}"
    )
    print("classes:", {c: f"{100 * s:.1f} %" for c, s in zip(CLASSES, dist, strict=True)})

    report = {"stats": stats, "folds": []}
    for first, last, train_end in folds(table):
        train = table.filter(pl.col("service_date") <= train_end)
        test = table.filter(pl.col("service_date").is_between(first, last))
        y = test["label"].to_numpy()
        preds = {
            "constant": baseline.constant(train, test),
            "B0 train history": baseline.hierarchical(train, test),
        }
        preds["LightGBM"], model = fit_lightgbm(train, test)
        res = {name: scores(p, y) for name, p in preds.items()}
        ref = res["B0 train history"]
        print(
            f"\n== test {first} -> {last} | train {train['service_date'].min()} -> {train_end}"
            f" ({train.height} rows) | test {test.height} rows,"
            f" late>=5|cancelled {100 * (y != 0).mean():.1f} %"
        )
        print(
            f"  {'model':18s} {'Brier6':>7s} {'logloss':>8s} {'Brier>=5':>9s}"
            f" {'ECE':>6s} {'AUC':>6s} {'vs B0':>7s}"
        )
        for name, r in res.items():
            skill = 1 - r["brier_late"] / ref["brier_late"]
            print(
                f"  {name:18s} {r['brier_multi']:7.4f} {r['log_loss']:8.4f} {r['brier_late']:9.4f}"
                f" {100 * r['ece_late']:5.1f}p {r['auc_late']:6.3f} {100 * skill:+6.1f} %"
            )
        q = 1 - preds["LightGBM"][:, 0]
        by = test.with_columns(
            pl.Series("q", q),
            pl.Series("q0", 1 - preds["B0 train history"][:, 0]),
            (pl.col("label") != 0).cast(pl.Float64).alias("yb"),
        )
        groups = (
            by.group_by("brand")
            .agg(
                pl.len().alias("n"),
                pl.col("yb").mean().alias("rate"),
                ((pl.col("q") - pl.col("yb")) ** 2).mean().alias("b_lgbm"),
                ((pl.col("q0") - pl.col("yb")) ** 2).mean().alias("b_b0"),
            )
            .sort("n", descending=True)
            .head(6)
        )
        print(
            "  by brand (Brier late>=5|cancelled, LightGBM vs B0):",
            "; ".join(
                f"{r['brand']} n={r['n']} rate={100 * r['rate']:.0f}% "
                f"{100 * (1 - r['b_lgbm'] / r['b_b0']):+.0f}%"
                for r in groups.iter_rows(named=True)
            ),
        )
        print(
            "  calibration LightGBM (predicted -> observed):",
            " ".join(
                f"{100 * a:.0f}->{100 * b:.0f}%"
                for a, b, _ in metrics.calibration_table(q, by["yb"].to_numpy())
            ),
        )
        gain = model.feature_importance("gain")
        names = CATEGORICAL + NUMERIC
        top = sorted(zip(names, gain / gain.sum(), strict=True), key=lambda t: -t[1])[:6]
        print("  most useful features:", ", ".join(f"{n} {100 * g:.0f}%" for n, g in top))
        report["folds"].append(
            {"test": [str(first), str(last)], "train_end": str(train_end), "scores": res}
        )
    (args.data / "evaluation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
