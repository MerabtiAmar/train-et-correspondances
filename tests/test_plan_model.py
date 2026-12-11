"""Booking-time connection model (tc.learn.plan_model) on synthetic connections."""

import json
from datetime import UTC, date, datetime, timedelta

import numpy as np
import polars as pl

from tc.learn import plan_model as pm

BUSY, QUIET = "87000001", "87000002"


def synthetic(days: int = 8, per_day: int = 1500, seed: int = 0):
    """Connections where the station matters (30 % vs 5 % missed) and short gaps a bit more."""
    rng = np.random.default_rng(seed)
    pairs, firsts = [], []
    for d in range(days):
        day = date(2026, 11, 17) + timedelta(days=d)
        noon = datetime(day.year, day.month, day.day, 6, tzinfo=UTC)
        for i in range(per_day):
            uic = BUSY if i % 2 else QUIET
            gap = int(rng.integers(5, 31))
            t = noon + timedelta(minutes=int(rng.integers(0, 720)))
            p = (0.30 if uic == BUSY else 0.05) * (1.3 if gap < 10 else 1.0)
            trip, trip_b = f"A{d}-{i}", f"B{d}-{i}"
            pairs.append({
                "service_date": day, "start_date": day, "uic": uic, "trip": trip,
                "train": str(1000 + i % 100), "category": "Train TER" if i % 3 else "TGV INOUI",
                "t": t, "start_date_b": day, "trip_b": trip_b, "train_b": str(2000 + i % 100),
                "category_b": "Train TER", "t_b": t + timedelta(minutes=gap), "gap": float(gap),
                "held": bool(rng.random() >= p),
            })  # fmt: skip
            firsts += [
                {"start_date": day, "trip_id": trip, "planned_dep": t - timedelta(minutes=90)},
                {"start_date": day, "trip_id": trip_b, "planned_dep": t - timedelta(minutes=10)},
            ]
    table = pl.DataFrame(firsts).with_columns(pl.lit(True).alias("is_first"))
    return pl.DataFrame(pairs), table


def test_basic_features_paris_time_and_run_times():
    all_pairs, table = synthetic(days=1, per_day=3)
    out = pm.with_basic_features(all_pairs, table)
    row = out.row(0, named=True)
    local = row["t"].astimezone(__import__("zoneinfo").ZoneInfo("Europe/Paris"))
    assert row["hour"] == local.hour + local.minute / 60
    assert row["weekday"] == local.isoweekday()
    assert row["run_a"] == 90 and row["run_b"] == row["gap"] + 10
    assert row["missed"] == (0.0 if row["held"] else 1.0)


def test_rates_are_smoothed_need_enough_connections_and_skip_the_own_day():
    rows = []
    for k, day in enumerate([date(2026, 11, 17), date(2026, 11, 18), date(2026, 11, 19)]):
        rows += [{"service_date": day, "uic": "X", "missed": 1.0 if k == 0 else 0.0}] * 40
        rows += [{"service_date": day, "uic": "Y", "missed": 0.0}] * 5
    df = pl.DataFrame(rows).with_columns(
        *(pl.lit("t").alias(c) for c in ("train", "train_b", "category", "category_b"))
    )
    tables = pm.rate_tables(df, prior=0.1)
    w17, w18, w19 = 0.5 ** (2 / 7), 0.5 ** (1 / 7), 1.0  # recency: half weight a week back
    assert tables["station"]["X"] == round((40 * w17 + 50 * 0.1) / (40 * (w17 + w18 + w19) + 50), 3)
    assert "Y" not in tables["station"]  # 15 connections < MIN_N
    enc = pm.out_of_fold(df)
    first_day = enc.filter((pl.col("service_date") == date(2026, 11, 17)) & (pl.col("uic") == "X"))
    # learnt on the two other days only (no miss there), shrunk to their overall rate (0)
    assert first_day["station"].unique().to_list() == [0.0]


def test_table_risk_matches_the_sites_rate_lookup():
    rates = {"gaps": [5, 6, 7], "rates": {"*": [0.3, 0.2, 0.1], "TGV INOUI": [0.5, 0.4, 0.35]}}
    df = pl.DataFrame(
        {"gap": [5.2, 6.6, 40.0, 3.0], "category": ["TGV INOUI", "Car", "Car", "TGV INOUI"]}
    )
    assert pm.table_risk(rates, df).tolist() == [0.5, 0.1, 0.1, 0.5]  # rounded, clamped gaps


def test_gate_compares_with_the_rate_table_the_site_would_show():
    gate = lambda gain, e, e_table: pm.passes_gate(  # noqa: E731
        {"brier_gain": gain, "ece": e, "ece_rate_table": e_table}
    )
    assert gate(0.012, 0.015, 0.012)
    assert gate(0.02, 0.035, 0.034)  # both off by 3-4 points (drift): the model is still better
    assert not gate(0.002, 0.015, 0.03)  # not more accurate than the table
    assert not gate(0.05, 0.03, 0.02)  # worse calibrated than the table, and over 2 points
    assert gate(0.025, 0.008, 0.003)  # well calibrated: the table being even closer is noise
    assert not gate(0.05, 0.055, 0.07)  # never published off by more than 5 points


def test_recency_weights_halve_every_week():
    from tc.learn.recency import recency_weights

    days = [date(2026, 12, 10), date(2026, 12, 3), date(2026, 11, 26)]
    w = recency_weights(pl.DataFrame({"service_date": days}))
    assert np.allclose(w, [1.0, 0.5, 0.25])
    assert np.allclose(recency_weights(pl.DataFrame({"service_date": days}), None), 1.0)


def test_train_and_export_learns_the_station_and_writes_the_gated_model(tmp_path, monkeypatch):
    monkeypatch.setattr(pm, "ROUNDS", 40)
    monkeypatch.setattr(pm, "PARAMS", {**pm.PARAMS, "min_data_in_leaf": 200})
    all_pairs, table = synthetic()
    days = sorted(all_pairs["service_date"].unique().to_list())
    metrics = pm.train_and_export(all_pairs, table, tmp_path, days)
    spec = json.loads((tmp_path / "model" / "plan.json").read_text(encoding="utf-8"))
    assert spec["enabled"] == pm.passes_gate(metrics) is True  # the station beats category x gap
    assert metrics["brier_gain"] > 0.05 and metrics["auc"] > metrics["auc_rate_table"]
    assert spec["features"] == pm.FEATURES and spec["gap_range"] == [5, 30]
    assert spec["rates"]["station"][BUSY] > 0.25 > 0.08 > spec["rates"]["station"][QUIET]
    assert len(spec["rates"]["train_a"]) == 100  # 120 connections each over 8 days
    assert spec["held_out"]["days"] == [str(days[-4]), str(days[-1])]


def test_missing_rates_become_nan_for_the_model():
    keys = pl.DataFrame({c: ["k"] for c in pm.KEYS.values()})
    df = pm.apply_rates(keys, {name: {} for name in pm.KEYS})
    assert all(np.isnan(df[name].cast(pl.Float64).to_numpy()[0]) for name in pm.KEYS)
