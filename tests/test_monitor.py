"""Daily check of the published models (tc.learn.monitor)."""

import json

import lightgbm as lgb
import numpy as np
import polars as pl
from test_plan_model import synthetic

from tc.learn import monitor
from tc.learn import plan_model as pm
from tc.learn.calibration import Isotonic
from tc.learn.demo_model import calibration_points, compact_tree, predict_exported


def test_vectorised_trees_match_the_reference_evaluation():
    rng = np.random.default_rng(1)
    x = rng.normal(size=(3000, 4))
    x[rng.random(x.shape) < 0.1] = np.nan  # missing values take the default branch
    y = (np.nan_to_num(x[:, 0]) + rng.normal(size=3000) > 0.5).astype(float)
    params = {"objective": "binary", "num_leaves": 7, "verbose": -1, "seed": 0}
    booster = lgb.train(params, lgb.Dataset(x, y), 20)
    raw = booster.predict(x)
    iso = Isotonic().fit(raw, y)
    spec = {
        "trees": [compact_tree(t["tree_structure"]) for t in booster.dump_model()["tree_info"]],
        "calibration": calibration_points(iso),
    }
    mine = monitor.predict(spec, x[:200])
    ref = np.array([predict_exported(spec, list(row))[1] for row in x[:200]])
    assert np.allclose(mine, ref, atol=1e-12)


def test_check_scores_only_the_days_the_published_model_never_saw(tmp_path, monkeypatch):
    monkeypatch.setattr(pm, "ROUNDS", 30)
    monkeypatch.setattr(pm, "PARAMS", {**pm.PARAMS, "min_data_in_leaf": 200})
    all_pairs, table = synthetic(days=9)
    days = sorted(all_pairs["service_date"].unique().to_list())
    pm.train_and_export(all_pairs, table, tmp_path, days[:-1])  # published: 8 days
    rates = {"gaps": list(range(5, 31)), "transfer_min": 3, "rates": {"*": [0.17] * 26}}
    (tmp_path / "model" / "connection_rates.json").write_text(json.dumps(rates), encoding="utf-8")
    plan_data = pm.with_basic_features(all_pairs, table)
    entries = monitor.check(tmp_path / "model", plan_data, live_data=pl.DataFrame())
    assert [e["day"] for e in entries] == [str(days[-1])]
    e = entries[0]
    assert e["pairs"] == 1500 and "live" not in e  # no live model published here
    assert e["rate_table"]["predicted"] == 0.17
    assert abs(e["plan"]["predicted"] - e["missed_rate"]) < 0.03  # calibrated on this synthetic
    assert e["plan"]["brier_gain_vs_table"] > 0.05 and e["plan"]["auc"] > 0.65


def test_record_merges_days_and_writes_the_job_summary(tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    entry = lambda day, missed: {  # noqa: E731
        "day": day, "pairs": 10, "missed_rate": missed,
        "rate_table": {"predicted": 0.09, "brier": 0.08, "ece": 0.02, "auc": 0.6},
        "plan": {"enabled": False, "predicted": 0.08, "brier": 0.07, "ece": 0.01, "auc": 0.7,
                 "brier_gain_vs_table": 0.125},
    }  # fmt: skip
    monitor.record(tmp_path, [entry("2026-12-09", 0.07)])
    doc = monitor.record(tmp_path, [entry("2026-12-09", 0.075), entry("2026-12-10", 0.06)])
    assert [(e["day"], e["missed_rate"]) for e in doc["entries"]] == [
        ("2026-12-09", 0.075),
        ("2026-12-10", 0.06),
    ]
    stored = json.loads((tmp_path / "monitoring.json").read_text(encoding="utf-8"))
    assert stored == doc
    text = summary.read_text(encoding="utf-8")
    assert (
        "| 2026-12-10 | 6.0% | 8.0% / 0.010 / 0.7 / +12.5% (off) | 9.0% / 0.020 | - / - |" in text
    )
