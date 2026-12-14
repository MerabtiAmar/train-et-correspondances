"""Nightly job: train the compact same-day connection model served by the site.

    uv run python -m tc.learn.demo_model --data <dir> [--download --repo <user/dataset>] --out site

Only features a browser can compute from the live GTFS-RT feed are used (see site/app/core.mjs,
which mirrors them). Each training pair gets a random question time 1-60 min before train A's
planned arrival. Exports:
- <out>/model/connection.json: trees, isotonic calibration, held-out metrics;
- <out>/model/plan.json: booking-time connection model (tc.learn.plan_model), with its gate;
- <out>/model/monitoring.json: yesterday's models scored on the days they never saw (monitor);
- <out>/model/history.json: one entry per retrain with both models' held-out metrics;
- <out>/geo/*, <out>/model/connection_rates.json: see tc.learn.site_data.
Metrics come from a model trained without the last TEST_DAYS days and scored on them; the
exported model is then retrained on every day.
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import lightgbm as lgb
import numpy as np
import polars as pl

from tc.learn import monitor
from tc.learn.alert_features import FEATURES as ALERT_FEATURES
from tc.learn.alert_features import alert_table, known_at
from tc.learn.calibration import Isotonic
from tc.learn.connections import TRANSFER_MIN, events, gap_baseline, pairs
from tc.learn.connections_sameday import pair_state
from tc.learn.evaluate import CALIBRATION_GROUPS, day_groups, fit_isotonic
from tc.learn.metrics import auc, brier, ece
from tc.learn.plan_model import passes_gate, train_and_export, with_basic_features
from tc.learn.punctuality import write as write_punctuality
from tc.learn.sameday import passed_stops
from tc.learn.site_data import latest_static, write_all
from tc.learn.table import booking_horizon, build_table

FEATURES = [
    "minutes_to_arrival", "gap", "slack_now", "known_delay_a", "minutes_ahead_a",
    "skipped_so_far_a", "has_known_a", "known_delay_b", "minutes_ahead_b", "skipped_so_far_b",
    "has_known_b", "hour", "weekday",
] + ALERT_FEATURES  # fmt: skip
PARAMS = {
    "objective": "binary", "learning_rate": 0.1, "num_leaves": 15, "min_data_in_leaf": 500,
    "lambda_l2": 1.0, "verbose": -1, "seed": 0, "num_threads": 0,
}  # fmt: skip
ROUNDS = 150
TEST_DAYS = 4
PARIS = ZoneInfo("Europe/Paris")
MAX_DAYS = 28
MAX_CAL_POINTS = 400


def download(dest: Path, repo: str, days: int = MAX_DAYS) -> None:
    from huggingface_hub import HfApi, snapshot_download

    files = HfApi().list_repo_files(repo, repo_type="dataset")
    reduced = sorted(f for f in files if f.startswith("reduced/") and f.endswith("day.parquet"))
    alerts = sorted(f for f in files if f.startswith("alerts/") and f.endswith("day.parquet"))
    statics = sorted({f.split("/")[1] for f in files if f.startswith("static/date=")})
    latest = statics[-1]
    snapshot_download(
        repo, repo_type="dataset", local_dir=dest,
        allow_patterns=[*reduced[-days:], *alerts[-days - 1:], *(f"static/{latest}/{t}.parquet" for t in
                        ("stops", "stop_times", "trips", "calendar_dates"))],
    )  # fmt: skip


def load_alerts(root: Path, all_pairs: pl.DataFrame) -> pl.DataFrame:
    """Archived alerts as (train, day) rows (tc.learn.alert_features); empty without archive."""
    files = sorted(Path(root).glob("alerts/date=*/day.parquet"))
    sd = all_pairs.schema["start_date"]
    if not files:
        empty = {"alert_id": pl.Utf8, "start_date": sd, "train": pl.Utf8, "kind": pl.Utf8,
                 "delay_min": pl.Int64, "first_seen_ts": pl.Datetime("ms", "UTC"),
                 "last_seen_ts": pl.Datetime("ms", "UTC")}  # fmt: skip
        return pl.DataFrame(schema=empty)
    return alert_table(pl.read_parquet(files), sd)


def with_alerts(data: pl.DataFrame, alerts: pl.DataFrame) -> pl.DataFrame:
    """Alert features of each question (pair_state output): alerts in the feed at T on A and B."""
    if "t_ask" not in data.columns:
        ahead = pl.duration(seconds=(pl.col("minutes_to_arrival") * 60).round().cast(pl.Int64))
        data = data.with_columns((pl.col("t") - ahead).alias("t_ask"))
    return known_at(data, alerts, "t_ask")


def matrix(df: pl.DataFrame) -> np.ndarray:
    return np.column_stack([df[c].cast(pl.Float64).to_numpy() for c in FEATURES])


def fit(train: pl.DataFrame) -> tuple[lgb.Booster, Isotonic]:
    """Final model on every training day + cross-fitted isotonic calibration (ADR 0007)."""
    y = (~train["held"]).cast(pl.Float64).to_numpy()
    groups = day_groups(train)
    oof = np.empty(train.height)
    for g in range(CALIBRATION_GROUPS):
        part = groups != g
        m = lgb.train(PARAMS, lgb.Dataset(matrix(train.filter(part)), y[part]), ROUNDS)
        oof[~part] = m.predict(matrix(train.filter(~part)))
    model = lgb.train(PARAMS, lgb.Dataset(matrix(train), y), ROUNDS)
    return model, fit_isotonic(oof, y)


def compact_tree(node: dict) -> dict:
    if "leaf_value" in node:
        return {"v": node["leaf_value"]}
    if node["decision_type"] != "<=":
        raise ValueError(f"unsupported split {node['decision_type']}")
    return {
        "f": node["split_feature"], "t": node["threshold"], "d": bool(node["default_left"]),
        "m": node["missing_type"], "l": compact_tree(node["left_child"]),
        "r": compact_tree(node["right_child"]),
    }  # fmt: skip


def calibration_points(iso: Isotonic) -> dict[str, list[float]]:
    idx = np.unique(np.linspace(0, len(iso.x) - 1, min(len(iso.x), MAX_CAL_POINTS)).astype(int))
    return {"x": iso.x[idx].round(6).tolist(), "y": iso.y[idx].round(6).tolist()}


def export(model: lgb.Booster, iso: Isotonic, meta: dict) -> dict:
    dump = model.dump_model()
    return {
        "kind": "connection-miss-probability", "version": 1, "features": FEATURES,
        "transfer_min": TRANSFER_MIN, "trees": [compact_tree(t["tree_structure"]) for t in dump["tree_info"]],
        "calibration": calibration_points(iso), **meta,
    }  # fmt: skip


def tree_value(node: dict, x: list[float]) -> float:
    """Reference evaluation of one exported tree (mirrored by evalTree in core.mjs)."""
    while "v" not in node:
        val = x[node["f"]]
        missing = math.isnan(val)
        if node["m"] == "NaN" and missing or node["m"] == "Zero" and (missing or val == 0.0):
            node = node["l"] if node["d"] else node["r"]
        else:
            node = node["l"] if (0.0 if missing else val) <= node["t"] else node["r"]
    return node["v"]


def predict_exported(spec: dict, x: list[float]) -> tuple[float, float]:
    """(raw probability, calibrated probability) of a missed connection."""
    raw = sum(tree_value(t, x) for t in spec["trees"])
    p = 1.0 / (1.0 + math.exp(-raw))
    return p, float(np.interp(p, spec["calibration"]["x"], spec["calibration"]["y"]))


def lead_bucket(lead: np.ndarray) -> np.ndarray:
    return np.where(lead <= 15, "1-15 min", np.where(lead <= 30, "16-30 min", "31-60 min"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path("site"))
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--repo", default="")
    args = ap.parse_args()
    if args.download:
        from tc.common.config import Settings

        repo = args.repo or Settings().hf_repo
        if not repo:
            raise SystemExit("--repo (or HF_REPO) is required with --download")
        download(args.data, repo)

    table, _ = build_table(args.data)
    arr, dep = events(table)
    all_pairs = pairs(arr, dep)
    rng = np.random.default_rng(0)
    lead = rng.uniform(1, 60, all_pairs.height)
    data = pair_state(all_pairs, passed_stops(booking_horizon(table)), lead)
    # SNCF alerts present in the feed at the question time, on train A and train B
    data = with_alerts(data, load_alerts(args.data, all_pairs))
    # Drop partial service days at the edges (first collection evening, runs of the next day).
    per_day = data.group_by("service_date").len()
    full = per_day.filter(pl.col("len") >= 0.3 * per_day["len"].median())["service_date"]
    data = data.filter(pl.col("service_date").is_in(full.implode()))
    days = sorted(data["service_date"].unique().to_list())
    # score yesterday's published models on the days they never saw, before replacing them
    plan_data = with_basic_features(all_pairs, table).filter(pl.col("service_date").is_in(days))
    checked = monitor.check(args.out / "model", plan_data, data)
    monitor.record(args.out / "model", checked)
    for e in checked:
        print(
            f"monitor {e['day']}: missed {e['missed_rate']}, plan {e['plan']}, table {e['rate_table']}"
        )
    test_days = days[-TEST_DAYS:]
    train, test = (
        data.filter(~pl.col("service_date").is_in(test_days)),
        data.filter(pl.col("service_date").is_in(test_days)),
    )

    model, iso = fit(train)
    y = (~test["held"]).cast(pl.Float64).to_numpy()
    q = iso.predict(model.predict(matrix(test)))
    ref = 1 - gap_baseline(train, test)
    buckets = lead_bucket(test["minutes_to_arrival"].to_numpy())
    per_lead = {}
    for b in ("1-15 min", "16-30 min", "31-60 min"):
        m = buckets == b
        per_lead[b] = {
            "pairs": int(m.sum()), "missed_rate": round(float(y[m].mean()), 4),
            "brier_gain_vs_margin_rule": round(1 - brier(q[m], y[m]) / brier(ref[m], y[m]), 4),
            "ece": round(ece(q[m], y[m]), 4), "auc": round(auc(q[m], y[m]), 4),
        }  # fmt: skip
        print(f"  held-out {b}: {per_lead[b]}")

    model, iso = fit(data)  # exported model: every day
    meta = {
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "data_days": [str(days[0]), str(days[-1])], "pairs": data.height,
        "held_out": {"days": [str(test_days[0]), str(test_days[-1])], "by_question_time": per_lead},
    }  # fmt: skip
    spec = export(model, iso, meta)
    x0 = matrix(data.head(200))
    lgb_p = model.predict(x0)
    mine = np.array([predict_exported(spec, list(row))[0] for row in x0])
    if not np.allclose(lgb_p, mine, atol=1e-9):
        raise SystemExit("exported trees disagree with LightGBM")
    (args.out / "model").mkdir(parents=True, exist_ok=True)
    (args.out / "geo").mkdir(parents=True, exist_ok=True)
    (args.out / "model" / "connection.json").write_text(
        json.dumps(spec, separators=(",", ":")), encoding="utf-8"
    )
    # booking-time connection model (published only if it beats the rate table, see plan_model)
    plan = train_and_export(all_pairs, table, args.out, days)
    print(f"plan model held-out: {plan}, enabled: {passes_gate(plan)}")
    model_dir = args.out / "model"
    load = lambda name: json.loads((model_dir / name).read_text(encoding="utf-8"))  # noqa: E731
    monitor.append_history(
        model_dir, monitor.history_entry(load("connection.json"), load("plan.json"))
    )
    today = datetime.now(PARIS).date()
    # three days: between midnight and the next nightly run, 'tomorrow' is already published
    days = [today + timedelta(days=k) for k in range(3)]
    sizes = write_all(args.data, args.out, days, all_pairs)
    punct = write_punctuality(table, latest_static(args.data), days, args.out)
    # newest archived day used, for the workflow's freshness check (scripts/nightly_fresh.py)
    newest = sorted(
        p.parent.name.removeprefix("date=") for p in args.data.glob("reduced/date=*/day.parquet")
    )
    (args.out / "model" / "archive.json").write_text(
        json.dumps({"newest_day": newest[-1] if newest else None}), encoding="utf-8"
    )
    sizes["model/punctuality*"] = sum(punct.values())
    print("site data:", {k: f"{v // 1024} KB" for k, v in sizes.items()})
    size = (args.out / "model" / "connection.json").stat().st_size
    print(
        f"exported {len(spec['trees'])} trees ({size // 1024} KB), {data.height} pairs, days {days[0]} -> {days[-1]}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
