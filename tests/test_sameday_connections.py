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
    d = date(2026, 11, 25)
    arr = events([
        [0, d, "S1", "A", "100", "TER", T0, 8.0, 8],          # arrives 09:00, 8 min late
        [1, d, "S1", "C", "300", "TER", T0, 0.0, CANC_BIN],   # cancelled there
    ])  # fmt: skip
    dep = events([
        [0, d, "S1", "B", "200", "TER", T0 + timedelta(minutes=10), 0.0, 0],  # gap 10
        [1, d, "S1", "D", "400", "TER", T0 + timedelta(minutes=40), 0.0, 0],  # gap 40: too far
        [2, d, "S2", "E", "500", "TER", T0 + timedelta(minutes=10), 0.0, 0],  # other station
        [3, d, "S1", "A", "100", "TER", T0 + timedelta(minutes=6), 0.0, 0],   # same train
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
    arr = events([[0, d, "S1", "A", "100", "TER", t_arr, 0.0, 0]])
    dep = events([[0, d, "S1", "B", "200", "TER", t_arr + timedelta(minutes=20), 0.0, 0]]).rename(
        {"ia": "ib"}
    )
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
