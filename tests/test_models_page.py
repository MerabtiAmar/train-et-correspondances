"""Model monitoring page helpers (site/app/models.mjs) and the retrain history (monitor)."""

from test_demo_model import ROOT, needs_node, run_node

from tc.learn import monitor

MODELS = (ROOT / "site" / "app" / "models.mjs").as_uri()


@needs_node
def test_page_helpers_gate_reason_ticks_and_french_formats(tmp_path):
    new_gate = {
        "brier_gain_min": 0.005,
        "ece_good": 0.02,
        "ece_vs_rate_table_max": 0.005,
        "ece_max": 0.05,
    }
    out = run_node(
        f'import * as m from "{MODELS}";\n'
        """const base = { enabled: false, brier_gain: 0.02, ece: 0.03, ece_rate_table: 0.02 };
const plan = (o) => ({ ...base, ...o });
const out = {
  published: m.gateReason(plan({ enabled: true })),
  accuracy: m.gateReason(plan({ brier_gain: 0.002, gate: input.gate })),
  calibration: m.gateReason(plan({ ece: 0.031, ece_rate_table: 0.024, gate: input.gate })),
  oldRule: m.gateReason(plan({ ece: 0.025 })),
  ticks: m.niceTicks(0.056, 0.131), ticks2: m.niceTicks(0, 0.08),
  fmt: [m.pct(0.1115), m.pts(0.0088), m.signed(0.0245), m.signed(-0.031), m.auc(0.6748),
    m.dayLabel("2026-12-10")],
};""",
        {"gate": new_gate},
        tmp_path,
    )
    assert out["published"] is None
    assert out["accuracy"].startswith("pas assez plus précis que le taux simple (+0,2 %")
    # limit = min(max(2 pt, 2.4 + 0.5 pt), 5 pt) = 2.9 pt
    assert out["calibration"] == "calibration insuffisante (écart 3,1 pt, limite 2,9 pt)"
    assert out["oldRule"] == "calibration insuffisante (écart 2,5 pt, limite 2,0 pt)"
    assert out["ticks"][0] <= 0.056 and out["ticks"][-1] >= 0.131 and len(out["ticks"]) <= 6
    assert out["ticks2"] == [0, 0.02, 0.04, 0.06, 0.08]
    assert out["fmt"] == ["11,2 %", "0,9 pt", "+2,5 %", "−3,1 %", "0,675", "10/12"]


def test_history_entry_and_append(tmp_path):
    by_time = {"1-15 min": {"brier_gain_vs_margin_rule": 0.54}}
    live = {"trained_at": "2026-12-11T19:41:00+00:00", "data_days": ["2026-11-17", "2026-12-10"],
            "pairs": 2186652, "held_out": {"by_question_time": by_time}}  # fmt: skip
    plan = {"trained_at": "2026-12-11T19:42:00+00:00", "data_days": ["2026-11-17", "2026-12-10"],
            "pairs": 2186652, "enabled": True, "gate": {"brier_gain_min": 0.005},
            "held_out": {"brier_gain": 0.0245, "ece": 0.0088}}  # fmt: skip
    entry = monitor.history_entry(live, plan)
    assert entry["trained_at"] == plan["trained_at"]  # the newest of the two models
    assert entry["plan"]["enabled"] and entry["plan"]["gate"] == {"brier_gain_min": 0.005}
    assert entry["live"]["by_question_time"]["1-15 min"]["brier_gain_vs_margin_rule"] == 0.54
    monitor.append_history(tmp_path, entry)
    doc = monitor.append_history(tmp_path, entry)  # same retrain twice: kept once
    assert len(doc["runs"]) == 1
    later = {**entry, "trained_at": "2026-12-12T03:50:00+00:00"}
    assert [r["trained_at"] for r in monitor.append_history(tmp_path, later)["runs"]] == [
        entry["trained_at"],
        later["trained_at"],
    ]


def test_reliability_bins():
    import numpy as np

    q = np.array([0.01, 0.015, 0.09, 0.095, 0.5])
    y = np.array([0.0, 0.0, 1.0, 0.0, 1.0])
    assert monitor.reliability(q, y) == [[2, 0.0125, 0.0], [2, 0.0925, 0.5], [1, 0.5, 1.0]]


def test_lists_are_spread_into_replace_children():
    """replaceChildren(a, list) prints '[object HTMLDivElement],...' (it happened in a tooltip):
    a mapped list must be spread."""
    import re

    for script in ("models.mjs", "ui.mjs"):
        code = (ROOT / "site" / "app" / script).read_text(encoding="utf-8")
        bad = re.findall(r"replaceChildren\((?:[^()]|\([^()]*\))*?(?<!\.\.\.)\b[\w.]+\.map\(", code)
        assert not bad, f"{script}: {bad}"


@needs_node
def test_precision_is_the_share_of_right_answers_between_0_and_1(tmp_path):
    # 900 connections announced ~5 % (4 % missed), 100 announced ~60 % (70 % missed)
    score = {"brier": 0.08, "bins": [[900, 0.05, 0.04], [100, 0.6, 0.7]]}
    out = run_node(
        f'import * as m from "{MODELS}";\n'
        "const s = input.s;\n"
        "const a = m.accuracy(s);\n"
        "const out = [m.observedShare(s.bins), a, m.accuracy(null), m.pct(a)];",
        {"s": score},
        tmp_path,
    )
    assert abs(out[0] - (900 * 0.04 + 100 * 0.7) / 1000) < 1e-12
    # "missed" said from 50 %: right for 96 % of the first group and 70 % of the second
    assert abs(out[1] - (900 * 0.96 + 100 * 0.7) / 1000) < 1e-12 and 0 <= out[1] <= 1
    assert out[2] is None and out[3] == "93,4 %"
