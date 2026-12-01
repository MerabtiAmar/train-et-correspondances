from datetime import UTC, date, datetime

import numpy as np
import polars as pl
import pyarrow.parquet as pq
import pytest

from tc.learn import baseline, metrics
from tc.learn.evaluate import encode, folds
from tc.learn.table import CANCELLED, NUMERIC, build_table
from tc.store.schema import TU_SCHEMA, rows_to_table

T0 = int(datetime(2026, 11, 25, 7, 0, tzinfo=UTC).timestamp())  # 08:00 Paris, a Wednesday
TRIP = "OCESN9896F1187_F:OUI:FR:Line::19ea029b-6782::87751008:82001000:14:2349:20261212"
TER = "OCESN846427F1187_F:TER:FR:Line::2916761F::87342014:87281006:15:2137:20261211"


def row(trip, stop, seq, t, delay, seen, trip_rel="SCHEDULED", stop_rel="SCHEDULED"):
    return {
        "feed_ts": seen, "start_date": "20261125", "trip_id": trip, "route_id": None,
        "trip_schedule_relationship": trip_rel, "stop_id": f"StopPoint:OCETGV INOUI-{stop}",
        "uic": stop, "stop_sequence": seq,
        "arrival_delay": delay, "departure_delay": delay,
        "arrival_time": None if t is None else t + (delay or 0),
        "departure_time": None if t is None else t + (delay or 0),
        "stop_schedule_relationship": stop_rel, "defect_flags": [],
        "first_seen_ts": seen, "last_seen_ts": seen, "n_updates": 1,
    }  # fmt: skip


def write_day(root, day, rows):
    path = root / "reduced" / f"date={day}" / "day.parquet"
    path.parent.mkdir(parents=True)
    pq.write_table(rows_to_table(rows, TU_SCHEMA), path)


@pytest.fixture
def table(tmp_path):
    write_day(
        tmp_path,
        "2026-11-25",
        [
            row(TRIP, "87751008", 1, T0, 0, T0),
            row(TRIP, "87318964", 2, T0 + 3600, 299, T0 + 3000),
            row(TRIP, "82001000", 3, T0 + 7200, 360, T0 + 6000),  # updated again next day
            row(TER, "87342014", None, None, None, T0, "CANCELED", "SKIPPED"),
            row(TER, "87342584", None, T0 + 900, 9600, T0, "CANCELED", "SKIPPED"),
        ],
    )
    write_day(tmp_path, "2026-11-26", [row(TRIP, "82001000", 3, T0 + 7200, 4000, T0 + 9000)])
    static = tmp_path / "static" / "date=2026-11-25" / "stop_times.parquet"
    static.parent.mkdir(parents=True)
    pl.DataFrame(
        {
            "trip_id": [TER],
            "stop_id": ["StopPoint:OCETGV INOUI-87342014"],
            "arrival_time": [None],
            "departure_time": ["21:37:00"],
        },
        schema={c: pl.String for c in ("trip_id", "stop_id", "arrival_time", "departure_time")},
    ).write_parquet(static)
    tbl, stats = build_table(tmp_path)
    return tbl, stats


def test_other_trip_id_formats():
    from tc.learn.table import ROUTE_RE, TRAIN_RE

    ids = pl.Series(
        "trip_id",
        [
            "OCEEA436129R5235_R:CTE:FR:Line::8440e055::87313874:87296442:10:1210:20261204",
            "OCESN862508F",
            "not-an-sncf-id",
        ],
    )
    df = (
        ids.to_frame()
        .with_columns(
            pl.col("trip_id").str.extract(TRAIN_RE, 1).alias("train"),
            pl.col("trip_id").str.extract_groups(ROUTE_RE).alias("g"),
        )
        .unnest("g")
    )
    assert df["train"].to_list() == ["436129", "862508", None]
    assert df["brand"].to_list() == ["CTE", None, None]
    assert df["origin"].to_list() == ["87313874", None, None]


def test_trip_id_is_parsed_into_stable_train_features(table):
    tbl, _ = table
    r = tbl.filter(pl.col("trip_id") == TRIP).row(0, named=True)
    assert (r["train"], r["brand"], r["origin"], r["dest"]) == (
        "9896",
        "OUI",
        "87751008",
        "82001000",
    )
    assert r["line"] == "19ea029b-6782"
    assert r["category"] == "TGV INOUI"


def test_outcome_classes_and_cancellations(table):
    tbl, stats = table
    by_stop = dict(zip(tbl["stop_id"].str.slice(-8).to_list(), tbl["label"].to_list(), strict=True))
    assert by_stop["87751008"] == 0  # on time
    assert by_stop["87318964"] == 0  # 4 min 59 s is still "<5"
    assert by_stop["82001000"] == 4  # latest state: 4000 s = 66.7 min -> ">=60"
    assert by_stop["87342014"] == CANCELLED and by_stop["87342584"] == CANCELLED
    assert stats["rows_out"] == 5


def test_class_boundaries():
    from tc.learn.table import label_expr

    delays = [-60, 0, 299, 300, 899, 900, 1799, 1800, 3599, 3600, None]
    df = pl.DataFrame(
        {
            "arrival_delay": delays,
            "departure_delay": [None] * len(delays),
            "trip_schedule_relationship": ["SCHEDULED"] * len(delays),
            "stop_schedule_relationship": ["SCHEDULED"] * len(delays),
        }
    )
    labels = df.select(label_expr().alias("label"))["label"].to_list()
    assert labels == [0, 0, 0, 1, 1, 2, 2, 3, 3, 4, None]


def test_latest_state_across_collection_days_wins(table):
    tbl, _ = table
    r = tbl.filter(pl.col("stop_id").str.ends_with("82001000")).row(0, named=True)
    assert r["delay_min"] == pytest.approx(4000 / 60)
    assert tbl.filter(pl.col("stop_id").str.ends_with("82001000")).height == 1


def test_planned_time_from_feed_or_static_fallback(table):
    tbl, _ = table
    planned = dict(
        zip(tbl["stop_id"].str.slice(-8).to_list(), tbl["planned"].to_list(), strict=True)
    )
    assert planned["87318964"] == datetime.fromtimestamp(T0 + 3600, UTC)  # arrival - delay
    # cancelled origin has no time in the feed: 21:37 Paris on the service day (UTC+1 in November)
    assert planned["87342014"] == datetime(2026, 11, 25, 20, 37, tzinfo=UTC)


def test_run_position_features(table):
    tbl, _ = table
    run = tbl.filter(pl.col("trip_id") == TRIP).sort("stop_rank")
    assert run["stop_rank"].to_list() == [0, 1, 2]
    assert run["n_stops"].to_list() == [3, 3, 3]
    assert run["is_first"].to_list() == [True, False, False]
    assert run["is_last"].to_list() == [False, False, True]
    assert run["min_from_origin"].to_list() == [0, 60, 120]
    r = run.row(0, named=True)
    assert r["hour"] == 8.0 and r["weekday"] == 3 and r["is_weekend"] is False


# ---- metrics -------------------------------------------------------------------------------


def test_metrics_on_known_values():
    y = np.array([0, 1])
    perfect = np.array([[1.0, 0, 0, 0, 0, 0], [0, 1.0, 0, 0, 0, 0]])
    assert metrics.brier_multi(perfect, y) == 0.0
    uniform = np.full((2, 6), 1 / 6)
    assert metrics.brier_multi(uniform, y) == pytest.approx(5 / 36 + 25 / 36)
    assert metrics.log_loss(uniform, y) == pytest.approx(np.log(6))
    q, yb = np.array([0.1, 0.1, 0.9, 0.9]), np.array([0.0, 0.0, 1.0, 1.0])
    assert metrics.brier(q, yb) == pytest.approx(0.01)
    assert metrics.ece(q, yb) == pytest.approx(0.1)
    assert metrics.auc(q, yb) == 1.0
    assert metrics.auc(np.array([0.5, 0.5]), np.array([0.0, 1.0])) == 0.5


# ---- baselines and folds -------------------------------------------------------------------


def frame(labels, trains, lines=None):
    n = len(labels)
    return pl.DataFrame(
        {
            "label": labels,
            "brand": ["OUI"] * n,
            "line": lines or ["L1"] * n,
            "train": trains,
            "uic": ["87000001"] * n,
        },
        schema_overrides={"label": pl.Int8},
    )


def test_b0_learns_a_train_history_and_falls_back_for_unknown_trains():
    train = frame([1] * 200 + [0] * 200, ["late"] * 200 + ["ontime"] * 200)
    test = frame([0, 0, 0], ["late", "ontime", "never-seen"])
    p = baseline.hierarchical(train, test, alpha=20.0)
    assert np.allclose(p.sum(axis=1), 1.0)
    assert p[0, 1] > 0.85 and p[1, 0] > 0.85  # each known train keeps its own history
    assert p[2, 0] == pytest.approx(p[2, 1], abs=0.01)  # unknown train: line average (50/50)


def test_encode_maps_unseen_categories_to_nan():
    cols = {"train": ["a", "b"], "brand": ["OUI", "OUI"], "line": ["L", "L"], "origin": ["1", "1"],
            "dest": ["2", "2"], "uic": ["3", "3"], "category": ["TGV", "TGV"]}  # fmt: skip
    num = {c: [0, 0] for c in NUMERIC}
    train = pl.DataFrame({**cols, **num})
    test = pl.DataFrame({**cols, **num}).with_columns(pl.Series("train", ["a", "zzz"]))
    x_train, x_test = encode(train, [test])
    assert x_train[:, 0].tolist() == [0.0, 1.0] or x_train[:, 0].tolist() == [1.0, 0.0]
    assert x_test[0, 0] == x_train[0, 0] and np.isnan(x_test[1, 0])


def test_folds_test_on_later_days_and_skip_partial_days():
    days = [date(2026, 11, d) for d in range(16, 31)]
    counts = [100] + [10_000] * 14  # the 16th is a partial collection day
    tbl = pl.DataFrame(
        {"service_date": [d for d, c in zip(days, counts, strict=True) for _ in range(c // 100)]}
    )
    (f1_first, f1_last, f1_train_end), (f2_first, f2_last, f2_train_end) = folds(tbl)
    assert (f2_first, f2_last) == (date(2026, 11, 27), date(2026, 11, 30))
    assert (f1_first, f1_last) == (date(2026, 11, 23), date(2026, 11, 26))
    assert f1_train_end == date(2026, 11, 22) and f2_train_end == date(2026, 11, 26)


def test_booking_horizon_drops_added_and_short_id_trips():
    from tc.learn.table import booking_horizon

    df = pl.DataFrame(
        {"is_added": [False, True, False], "brand": ["OUI", "OUI", None], "label": [0, 0, 5]}
    )
    assert booking_horizon(df)["label"].to_list() == [0]


def test_day_groups_mix_days_round_robin():
    from tc.learn.evaluate import day_groups

    days = [date(2026, 11, d) for d in range(16, 23)]  # Mon..Sun
    df = pl.DataFrame({"service_date": [d for d in days for _ in range(2)]})
    g = day_groups(df, 3)
    assert g.tolist() == [0, 0, 1, 1, 2, 2, 0, 0, 1, 1, 2, 2, 0, 0]
