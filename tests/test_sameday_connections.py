from datetime import UTC, date, datetime, timedelta

import numpy as np
import polars as pl
import pytest

from tc.learn.connections import CANC_BIN, N_BINS, hold_probability, pairs
from tc.learn.sameday import add_sameday

T0 = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)


def run(delays, labels=None, trip="T1"):
    n = len(delays)
    return pl.DataFrame(
        {
            "start_date": ["20261125"] * n,
            "trip_id": [trip] * n,
            "planned": [T0 + timedelta(minutes=30 * i) for i in range(n)],
            "delay_min": delays,
            "label": labels or [0] * n,
            "stop_rank": list(range(n)),
        },
        schema_overrides={"label": pl.Int8, "stop_rank": pl.Int32},
    )


def by_rank(df):
    return {r["stop_rank"]: r for r in df.iter_rows(named=True)}


def test_sameday_only_uses_stops_already_passed():
    # stops at 09:00 (+10 min late), 09:30 (+20), 10:00 (target)
    t = run([10.0, 20.0, 0.0])
    r = by_rank(add_sameday(t, 15))[2]  # asked at 09:45: stop 1 passes at 09:50 -> not yet
    assert r["has_known"] and r["known_delay"] == 10.0 and r["minutes_ahead"] == 60
    r = by_rank(add_sameday(t, 5))[2]  # asked at 09:55: stop 1 passed at 09:50
    assert r["known_delay"] == 20.0 and r["minutes_ahead"] == 30


def test_sameday_first_stop_has_nothing_known():
    r = by_rank(add_sameday(run([10.0, 20.0, 0.0]), 15))[0]
    assert not r["has_known"] and r["known_delay"] is None and r["minutes_ahead"] is None


def test_sameday_counts_skipped_stops_and_hides_their_delay():
    t = run([10.0, 999.0, 0.0], labels=[0, 5, 0])  # stop 1 skipped: counted at its planned time
    r = by_rank(add_sameday(t, 15))[2]  # asked at 09:45, after 09:30
    assert r["skipped_so_far"] == 1 and r["known_delay"] is None and r["has_known"]


def test_sameday_late_train_has_not_passed_yet():
    # 50 min late at 09:00 -> passes at 09:50: unknown when asking at 09:25 about the 09:30 stop
    r = by_rank(add_sameday(run([50.0, 0.0]), 5))[1]
    assert not r["has_known"] and r["known_delay"] is None


def test_sameday_never_mixes_runs():
    t = pl.concat([run([10.0, 0.0], trip="A"), run([15.0, 0.0], trip="B")])
    out = add_sameday(t, 5).filter(pl.col("stop_rank") == 1)
    assert dict(zip(out["trip_id"], out["known_delay"], strict=True)) == {"A": 10.0, "B": 15.0}


# ---- connections ---------------------------------------------------------------------------


def events(rows):
    return pl.DataFrame(
        rows,
        schema={
            "ia": pl.UInt32,
            "service_date": pl.Date,
            "start_date": pl.String,
            "stop_rank": pl.Int32,
            "uic": pl.String,
            "trip": pl.String,
            "train": pl.String,
            "category": pl.String,
            "t": pl.Datetime("ms", "UTC"),
            "delay": pl.Float64,
            "bin": pl.Int32,
        },  # fmt: skip
        orient="row",
    )


def test_pairs_window_and_outcome():
    d, sd = date(2026, 11, 25), "20261125"
    m = timedelta(minutes=1)
    # A arrives 09:00 8 min late; C is cancelled there
    arr = events([
        [0, d, sd, 1, "S1", "A", "100", "TER", T0, 8.0, 8],
        [1, d, sd, 1, "S1", "C", "300", "TER", T0, 0.0, CANC_BIN],
    ])  # fmt: skip
    # B: gap 10; D: gap 40, too far; E: other station; A's own departure (6 min after)
    dep = events([
        [0, d, sd, 1, "S1", "B", "200", "TER", T0 + 10 * m, 0.0, 0],
        [1, d, sd, 1, "S1", "D", "400", "TER", T0 + 40 * m, 0.0, 0],
        [2, d, sd, 1, "S2", "E", "500", "TER", T0 + 10 * m, 0.0, 0],
        [3, d, sd, 1, "S1", "A", "100", "TER", T0 + 6 * m, 0.0, 0],
    ]).rename({"ia": "ib"})  # fmt: skip
    p = pairs(arr, dep, transfer=3).sort("trip")
    p = p.sort("trip", "trip_b")
    # D is too far, E at another station; A's own departure pairs with C but never with A
    assert p.select("trip", "trip_b").rows() == [("A", "B"), ("C", "A"), ("C", "B")]
    assert p["held"].to_list() == [False, False, False]  # 8 late > 10 - 3; C cancelled
    p2 = pairs(arr, dep, transfer=2).sort("trip", "trip_b")
    assert p2["held"].to_list() == [True, False, False]  # 8 late <= 10 - 2


def test_pairs_across_a_bucket_boundary():
    d = date(2026, 11, 25)
    t_arr = datetime(2026, 11, 25, 9, 25, tzinfo=UTC)  # buckets are 30 min: 09:00-09:30
    arr = events([[0, d, "20261125", 1, "S1", "A", "100", "TER", t_arr, 0.0, 0]])
    dep = events(
        [[0, d, "20261125", 1, "S1", "B", "200", "TER", t_arr + timedelta(minutes=20), 0.0, 0]]
    ).rename({"ia": "ib"})
    assert pairs(arr, dep).height == 1


def onehot(k):
    p = np.zeros((1, N_BINS))
    p[0, k] = 1.0
    return p


def test_hold_probability():
    assert hold_probability(onehot(10), onehot(0), np.array([8.0]))[0] == 0.0
    assert hold_probability(onehot(10), onehot(0), np.array([10.0]))[0] == 1.0
    assert hold_probability(onehot(10), onehot(5), np.array([7.0]))[0] == 1.0  # B late too
    assert hold_probability(onehot(CANC_BIN), onehot(0), np.array([20.0]))[0] == 0.0
    assert hold_probability(onehot(0), onehot(CANC_BIN), np.array([20.0]))[0] == 0.0
    half = np.zeros((1, N_BINS))
    half[0, [0, 20]] = 0.5  # A on time or 20 min late
    assert hold_probability(half, onehot(0), np.array([12.0]))[0] == pytest.approx(0.5)


# ---- calibration and same-day connections --------------------------------------------------


def test_isotonic_pools_violators_and_keeps_order():
    from tc.learn.calibration import Isotonic

    iso = Isotonic().fit(np.array([0.1, 0.2, 0.3]), np.array([1.0, 0.0, 1.0]))
    # 0.1 and 0.2 violate the order (1 then 0): pooled into one block of mean 0.5
    assert iso.y.tolist() == pytest.approx([0.5, 1.0]) and iso.x.tolist() == pytest.approx(
        [0.15, 0.3]
    )
    assert iso.predict(np.array([0.0, 0.3, 0.9])).tolist() == pytest.approx([0.5, 1.0, 1.0])
    rng = np.random.default_rng(0)
    raw = rng.uniform(0, 1, 20_000)
    y = (rng.uniform(0, 1, raw.size) < raw**3).astype(float)  # raw score is over-confident
    cal = Isotonic().fit(raw, y)
    fixed = cal.predict(raw)
    assert np.all(np.diff(fixed[np.argsort(raw)]) >= -1e-12)  # monotone
    from tc.learn.metrics import ece

    assert ece(fixed, y) < 0.02 < ece(raw, y)


def stop_row(trip, train, rank, n, uic, planned, delay, label=0):
    return {
        "service_date": date(2026, 11, 25), "start_date": "20261125", "trip_id": trip,
        "train": train, "brand": "TER", "category": "Train TER", "is_added": False,
        "stop_rank": rank, "is_first": rank == 0, "is_last": rank == n - 1, "uic": uic,
        "planned": planned, "planned_arr": planned, "planned_dep": planned, "delay_min": delay,
        "arr_delay_min": delay, "dep_delay_min": delay, "label": label,
    }  # fmt: skip


def test_pair_state_knows_only_what_has_happened():
    from tc.learn.connections import events
    from tc.learn.connections_sameday import pair_state
    from tc.learn.sameday import passed_stops

    t8 = datetime(2026, 11, 25, 8, 0, tzinfo=UTC)
    table = pl.DataFrame(
        [
            stop_row("A", "100", 0, 2, "X", t8, 7.0),
            stop_row("A", "100", 1, 2, "S", t8 + timedelta(minutes=60), 9.0),
            stop_row("B", "200", 0, 2, "S", t8 + timedelta(minutes=70), 0.0),
            stop_row("B", "200", 1, 2, "Y", t8 + timedelta(minutes=100), 0.0),
        ]
    ).with_columns(pl.col("label").cast(pl.Int8), pl.col("stop_rank").cast(pl.Int32))
    arr, dep = events(table)
    p = pairs(arr, dep)
    assert p.select("trip", "trip_b", "gap").rows() == [("A", "B", 10.0)]
    assert p["held"].to_list() == [False]  # A arrives 9 min late, 7 min of slack
    passed = passed_stops(table)
    s30 = pair_state(p, passed, 30).row(0, named=True)  # asked 08:30: A passed X at 08:07
    assert s30["has_known_a"] and s30["known_delay_a"] == 7.0 and s30["minutes_ahead_a"] == 60
    assert not s30["has_known_b"]  # B starts at S: nothing known yet
    assert s30["slack_now"] == pytest.approx(10 - 3 - 7)
    s60 = pair_state(p, passed, 60).row(0, named=True)  # asked 08:00: X not passed yet
    assert not s60["has_known_a"] and s60["slack_now"] == pytest.approx(7)
