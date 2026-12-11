"""Daily check of the models the site served. Before the nightly job retrains, the published
booking-time model (model/plan.json), rate table (model/connection_rates.json) and live model
(model/connection.json) are scored on each complete day newer than their training data, i.e. a
day they never saw. Results are appended to model/monitoring.json (last MAX_ENTRIES days) and,
in GitHub Actions, to the job summary.

The first sign of drift is the mean predicted risk moving away from the observed miss rate (as
between late November and early December 2026); Brier, ECE and AUC give the rest.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import polars as pl

from tc.learn.metrics import auc, brier, ece
from tc.learn.plan_model import apply_rates, table_risk

MAX_ENTRIES = 120


def tree_raw(node: dict, x: np.ndarray) -> np.ndarray:
    """One exported tree (demo_model.compact_tree) on every row of x at once."""
    out = np.zeros(len(x))
    stack = [(node, np.arange(len(x)))]
    while stack:
        n, idx = stack.pop()
        if not len(idx):
            continue
        if "v" in n:
            out[idx] += n["v"]
            continue
        val = x[idx, n["f"]]
        miss = np.isnan(val)
        if n["m"] == "NaN":
            left = np.where(miss, n["d"], val <= n["t"])
        elif n["m"] == "Zero":
            left = np.where(miss | (val == 0), n["d"], val <= n["t"])
        else:  # missing values count as 0
            left = np.where(miss, n["t"] >= 0.0, val <= n["t"])
        left = left.astype(bool)
        stack += [(n["l"], idx[left]), (n["r"], idx[~left])]
    return out


def predict(spec: dict, x: np.ndarray) -> np.ndarray:
    """Calibrated probabilities of an exported model (same as core.mjs predict)."""
    raw = sum(tree_raw(t, x) for t in spec["trees"])
    p = 1.0 / (1.0 + np.exp(-raw))
    return np.interp(p, spec["calibration"]["x"], spec["calibration"]["y"])


# risk bins of the reliability curve (most connections are predicted under 20 %)
BIN_EDGES = [0.0, 0.02, 0.04, 0.06, 0.08, 0.10, 0.13, 0.16, 0.20, 0.30, 0.50, 1.0]


def reliability(q: np.ndarray, y: np.ndarray) -> list[list]:
    """[[connections, mean predicted, share missed], ...] per risk bin (empty bins left out)."""
    idx = np.clip(np.searchsorted(BIN_EDGES, q, side="right") - 1, 0, len(BIN_EDGES) - 2)
    out = []
    for b in range(len(BIN_EDGES) - 1):
        m = idx == b
        if m.any():
            out.append([int(m.sum()), round(float(q[m].mean()), 4), round(float(y[m].mean()), 4)])
    return out


def scores(q: np.ndarray, y: np.ndarray) -> dict:
    return {
        "predicted": round(float(q.mean()), 4), "brier": round(brier(q, y), 5),
        "ece": round(ece(q, y), 4), "auc": round(auc(q, y), 4) if 0 < y.mean() < 1 else None,
        "bins": reliability(q, y),
    }  # fmt: skip


def features(df: pl.DataFrame, names: list[str]) -> np.ndarray:
    return np.column_stack([df[c].cast(pl.Float64).to_numpy() for c in names])


def _load(path: Path) -> dict | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def check(model_dir: Path, plan_data: pl.DataFrame, live_data: pl.DataFrame) -> list[dict]:
    """Entries for the days newer than the published models' data (none if nothing published).
    plan_data: tc.learn.plan_model.with_basic_features output; live_data: the live model's
    training rows (demo_model), both restricted to complete days."""
    plan, rates, live = (
        _load(model_dir / f) for f in ("plan.json", "connection_rates.json", "connection.json")
    )
    if plan is None or rates is None:
        return []
    seen = str(plan["data_days"][1])
    days = sorted(d for d in plan_data["service_date"].unique().to_list() if str(d) > seen)
    entries = []
    for day in days:
        p = plan_data.filter(pl.col("service_date") == day)
        y = p["missed"].to_numpy()
        table = scores(table_risk(rates, p), y)
        entry = {
            "day": str(day),
            "pairs": p.height,
            "missed_rate": round(float(y.mean()), 4),
            "rate_table": table,
        }
        q = predict(plan, features(apply_rates(p, plan["rates"]), plan["features"]))
        entry["plan"] = {"enabled": plan["enabled"], **scores(q, y)}
        entry["plan"]["brier_gain_vs_table"] = round(1 - entry["plan"]["brier"] / table["brier"], 4)
        if live is not None and str(day) > str(live["data_days"][1]):
            lv = live_data.filter(pl.col("service_date") == day)
            yl = (~lv["held"]).cast(pl.Float64).to_numpy()
            entry["live"] = {
                "pairs": lv.height,
                **scores(predict(live, features(lv, live["features"])), yl),
            }
        entries.append(entry)
    return entries


def record(model_dir: Path, entries: list[dict]) -> dict:
    """Append to model_dir/monitoring.json (one entry per day, newest wins) and summarise."""
    path = model_dir / "monitoring.json"
    history = (_load(path) or {"entries": []})["entries"]
    by_day = {e["day"]: e for e in history} | {e["day"]: e for e in entries}
    kept = [by_day[d] for d in sorted(by_day)][-MAX_ENTRIES:]
    doc = {
        "about": "Published models scored each night on a day they never saw (tc.learn.monitor).",
        "entries": kept,
    }
    model_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and entries:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(markdown(entries))
    return doc


def history_entry(live: dict | None, plan: dict | None) -> dict:
    """What one retrain produced: training window, size and held-out metrics of both models
    (from the exported model/connection.json and model/plan.json)."""
    entry: dict = {}
    if live is not None:
        entry |= {
            "trained_at": live["trained_at"],
            "data_days": live["data_days"],
            "pairs": live["pairs"],
        }
        entry["live"] = live["held_out"]
    if plan is not None:
        entry["trained_at"] = max(entry.get("trained_at", ""), plan["trained_at"])
        entry.setdefault("data_days", plan["data_days"])
        entry["plan"] = {"enabled": plan["enabled"], "pairs": plan["pairs"], **plan["held_out"]}
        entry["plan"]["gate"] = plan.get("gate")
    return entry


def append_history(model_dir: Path, entry: dict, max_entries: int = 730) -> dict:
    """model_dir/history.json: one entry per retrain, oldest first."""
    path = model_dir / "history.json"
    runs = (_load(path) or {"runs": []})["runs"]
    runs = [r for r in runs if r.get("trained_at") != entry.get("trained_at")] + [entry]
    about = "One entry per retrain: training window and held-out metrics (tc.learn.monitor)."
    doc = {"about": about, "runs": runs[-max_entries:]}
    path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return doc


def markdown(entries: list[dict]) -> str:
    rows = [
        "### Models served yesterday, scored on a day they never saw\n",
        "| day | missed | booking model: predicted / ECE / AUC / Brier gain "
        "| rate table: predicted / ECE | live: ECE / AUC |",
        "|---|---|---|---|---|",
    ]
    for e in entries:
        p, t, lv = e["plan"], e["rate_table"], e.get("live", {})
        off = "" if p["enabled"] else " (off)"
        rows.append(
            f"| {e['day']} | {e['missed_rate']:.1%} "
            f"| {p['predicted']:.1%} / {p['ece']:.3f} / {p['auc']} "
            f"/ {p['brier_gain_vs_table']:+.1%}{off} "
            f"| {t['predicted']:.1%} / {t['ece']:.3f} "
            f"| {lv.get('ece', '-')} / {lv.get('auc', '-')} |"
        )
    return "\n".join(rows) + "\n"
