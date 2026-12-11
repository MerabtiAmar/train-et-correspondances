"""The browser must compute exactly what Python trained on: model export, JS model, JS decoder,
JS connection features (end to end against the real Python pipeline)."""

import json
import math
import os
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pyarrow.parquet as pq
import pytest
from google.transit import gtfs_realtime_pb2 as gtfs
from helpers import feed, stop, trip_entity

from tc.ingest.decode import decode_feed, header_timestamp
from tc.ingest.parse_alerts import alert_rows
from tc.ingest.parse_tu import trip_update_rows
from tc.ingest.reduce import Reducer
from tc.learn.calibration import Isotonic
from tc.learn.connections import events, pairs
from tc.learn.connections_sameday import pair_state
from tc.learn.demo_model import FEATURES, export, load_alerts, predict_exported, with_alerts
from tc.learn.sameday import passed_stops
from tc.learn.table import booking_horizon, build_table
from tc.store.schema import ALERTS_KEY, ALERTS_SCHEMA, TU_KEY, TU_SCHEMA, rows_to_table

ROOT = Path(__file__).resolve().parent.parent
CORE = (ROOT / "site" / "app" / "core.mjs").as_uri()
ALERTS_MODULE = (ROOT / "site" / "app" / "alerts.mjs").as_uri()
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node not installed")


def run_node(script: str, payload: dict, tmp_path: Path) -> dict:
    src, dst = tmp_path / "in.json", tmp_path / "out.json"
    src.write_text(json.dumps(payload), encoding="utf-8")
    code = (
        f'import * as core from "{CORE}";\n'
        'import { readFileSync, writeFileSync } from "node:fs";\n'
        "const input = JSON.parse(readFileSync(process.env.TC_IN, 'utf8'));\n"
        f"{script}\n"
        "writeFileSync(process.env.TC_OUT, JSON.stringify(out));\n"
    )
    env = {**os.environ, "TC_IN": str(src), "TC_OUT": str(dst)}
    res = subprocess.run(
        [NODE, "--input-type=module", "-e", code], capture_output=True, text=True, env=env
    )
    assert res.returncode == 0, res.stderr
    return json.loads(dst.read_text(encoding="utf-8"))


def small_model():
    rng = np.random.default_rng(0)
    x = rng.normal(size=(3000, len(FEATURES)))
    x[rng.random(x.shape) < 0.15] = np.nan  # missing values, as in real features
    x[:, 6] = rng.integers(0, 2, len(x))  # a boolean feature with exact zeros
    y = ((np.nan_to_num(x[:, 2]) + 0.5 * x[:, 6] + rng.normal(size=len(x))) > 0.8).astype(float)
    params = {
        "objective": "binary",
        "num_leaves": 15,
        "min_data_in_leaf": 20,
        "verbose": -1,
        "seed": 0,
    }
    model = lgb.train(params, lgb.Dataset(x, y), 40)
    iso = Isotonic().fit(model.predict(x), y)
    return model, export(model, iso, {}), x


def test_exported_trees_match_lightgbm():
    model, spec, x = small_model()
    expected = model.predict(x[:300])
    mine = np.array([predict_exported(spec, list(row))[0] for row in x[:300]])
    assert np.allclose(expected, mine, atol=1e-12)
    assert spec["features"] == FEATURES and len(spec["trees"]) == 40


@needs_node
def test_js_model_matches_python(tmp_path):
    _, spec, x = small_model()
    rows = [[None if math.isnan(v) else v for v in row] for row in x[:300]]
    out = run_node("const out = input.rows.map((r) => core.predict(input.spec, r));",
                   {"spec": spec, "rows": rows}, tmp_path)  # fmt: skip
    for row, got in zip(x[:300], out, strict=True):
        raw, cal = predict_exported(spec, list(row))
        assert got["raw"] == pytest.approx(raw, abs=1e-12)
        assert got["calibrated"] == pytest.approx(cal, abs=1e-12)


@needs_node
def test_js_decoder_reads_the_real_sncf_snapshot(tmp_path):
    path = ROOT / "tests" / "fixtures" / "trip_updates.pb"
    msg = decode_feed(path.read_bytes())
    out = run_node(
        """const f = core.decodeFeed(readFileSync(input.path));
const out = { ts: f.timestamp, trips: f.trips.length,
  stops: f.trips.reduce((n, t) => n + t.stops.length, 0),
  first: f.trips[0], cancelled: f.trips.filter((t) => t.rel === core.TRIP_CANCELED).length };""",
        {"path": str(path)},
        tmp_path,
    )
    trips = [e.trip_update for e in msg.entity if e.HasField("trip_update")]
    assert out["ts"] == header_timestamp(msg)
    assert out["trips"] == len(trips)
    assert out["stops"] == sum(len(t.stop_time_update) for t in trips)
    canc = sum(t.trip.schedule_relationship == gtfs.TripDescriptor.CANCELED for t in trips)
    assert out["cancelled"] == canc
    t0, s0 = trips[0], trips[0].stop_time_update[0]
    first = out["first"]
    assert first["tripId"] == t0.trip.trip_id and first["startDate"] == t0.trip.start_date
    got = first["stops"][0]
    assert got["stopId"] == s0.stop_id
    assert got["arrDelay"] == (s0.arrival.delay if s0.arrival.HasField("delay") else None)
    assert got["depTime"] == (s0.departure.time if s0.departure.HasField("time") else None)


TA = "OCESN100F1187_F:TER:FR:Line::L1::87000001:87000003:3:1000:20261231"
TB = "OCESN200F1187_F:TER:FR:Line::L2::87000002:87000009:2:1040:20261231"


def stop_point(uic):
    return f"StopPoint:OCETrain TER-{uic}"


def alerts_feed(ts: int, alerts: list[tuple[str, str, int, str, str]]):
    """GTFS-RT alerts: (id, trip id, period start, header, description)."""
    msg = feed(ts)
    for alert_id, trip_id, start, header, description in alerts:
        ent = msg.entity.add()
        ent.id = alert_id
        ent.alert.active_period.add().start = start
        ent.alert.informed_entity.add().trip.trip_id = trip_id
        for field, text in (("header_text", header), ("description_text", description)):
            tr = getattr(ent.alert, field).translation.add()
            tr.text, tr.language = text, "fr"
    return msg


def archive(root, kind: str, rows, key, schema) -> None:
    reducer = Reducer(key)
    reducer.add_snapshot(rows)
    day = root / kind / "date=2026-11-25" / "day.parquet"
    day.parent.mkdir(parents=True)
    pq.write_table(rows_to_table(reducer.rows(), schema), day)


@needs_node
def test_js_connection_features_match_the_python_pipeline(tmp_path):
    t8 = int(datetime(2026, 11, 25, 8, 0, tzinfo=UTC).timestamp())
    msg = feed(t8 + 3 * 3600)
    m = 60
    trip_entity(msg, trip_id=TA, start_date="20261125", stops=[
        stop(stop_point("87000001"), 1, d_delay=7 * m, d_time=t8 + 7 * m),
        stop(stop_point("87000002"), 2, a_delay=9 * m, a_time=t8 + 69 * m, d_delay=9 * m, d_time=t8 + 71 * m),
        stop(stop_point("87000003"), 3, a_delay=9 * m, a_time=t8 + 129 * m),
    ])  # fmt: skip
    trip_entity(msg, trip_id=TB, start_date="20261125", stops=[
        stop(stop_point("87000002"), 1, d_delay=0, d_time=t8 + 70 * m),
        stop(stop_point("87000009"), 2, a_delay=0, a_time=t8 + 100 * m),
    ])  # fmt: skip

    # Alerts in the feed at the question time (08:30 UTC): a delay on A, works and an
    # information on B; an alert on A for another day must not count.
    asked = t8 + 30 * m
    al = alerts_feed(asked, [
        ("1", TA.split(":")[0], t8, "Retard", "<p>Ce train circule avec un retard de 15 à 25 minutes.</p>"),
        ("2", TB.split(":")[0], t8, "Plus d'information :", "<p>En raison de travaux, votre train est modifié.</p>"),
        ("3", TB.split(":")[0], t8, "Information", "<p>Composition réduite.</p>"),
        ("4", TA.split(":")[0], t8 + 2 * 86400, "Suppression", "<p>Votre train ne circule pas.</p>"),
    ])  # fmt: skip

    # Python: the real pipeline (parser -> reducer -> archive file -> learning table -> pairs)
    data = tmp_path / "data"
    archive(data, "reduced", trip_update_rows(msg, msg.header.timestamp), TU_KEY, TU_SCHEMA)
    archive(data, "alerts", alert_rows(al, asked), ALERTS_KEY, ALERTS_SCHEMA)
    table, _ = build_table(data)
    arr, dep = events(table)
    p = pairs(arr, dep)
    assert p.select("trip", "trip_b", "gap").rows() == [(TA, TB, 10.0)]
    state = pair_state(p, passed_stops(booking_horizon(table)), 30)
    py = with_alerts(state, load_alerts(data, p)).row(0, named=True)

    # JS: the same feed, asked 30 min before A's planned arrival (09:00 UTC -> 08:30)
    out = run_node(
        """const f = core.decodeFeed(Uint8Array.from(input.bytes));
const { indexAlerts } = await import(input.alertsModule);
const alerts = indexAlerts(core.decodeFeed(Uint8Array.from(input.alerts)));
const r = core.connections(f, "100", "87000002", input.now, input.spec, alerts);
const out = { features: r.connections.map((c) => c.features), trains: r.connections.map((c) => c.train) };""",
        {"bytes": list(msg.SerializeToString()), "now": asked,
         "alerts": list(al.SerializeToString()), "alertsModule": ALERTS_MODULE,
         "spec": {"transfer_min": 3, "features": FEATURES, "trees": [], "calibration": {"x": [0, 1], "y": [0, 1]}}},
        tmp_path,
    )  # fmt: skip
    assert out["trains"] == ["200"]
    js = out["features"][0]
    for f in FEATURES:
        want = py[f]
        want = None if want is None else float(want)
        got = js[f]
        assert (got is None and want is None) or got == pytest.approx(want), f
    assert js["known_delay_a"] == 7.0 and js["slack_now"] == pytest.approx(0.0)
    assert js["has_known_b"] == 0 and js["hour"] == pytest.approx(10.0) and js["weekday"] == 3
    assert [js[f"alert_{k}_a"] for k in ("cancel", "delay", "other", "any", "delay_min")] == [
        0,
        1,
        0,
        1,
        25,
    ]
    assert [js[f"alert_{k}_b"] for k in ("cancel", "delay", "other", "any", "delay_min")] == [
        0,
        0,
        1,
        1,
        None,
    ]


@needs_node
def test_js_station_views(tmp_path):
    t8 = int(datetime(2026, 11, 25, 8, 0, tzinfo=UTC).timestamp())
    msg = feed(t8)
    m = 60
    trip_entity(msg, trip_id=TA, start_date="20261125", stops=[
        stop(stop_point("87000001"), 1, d_delay=7 * m, d_time=t8 + 7 * m),
        stop(stop_point("87000002"), 2, a_delay=9 * m, a_time=t8 + 69 * m, d_delay=9 * m, d_time=t8 + 71 * m),
        stop(stop_point("87000003"), 3, a_delay=9 * m, a_time=t8 + 129 * m),
    ])  # fmt: skip
    trip_entity(msg, trip_id=TB, start_date="20261125", stops=[
        stop(stop_point("87000002"), 1, d_delay=0, d_time=t8 + 70 * m),
        stop(stop_point("87000009"), 2, a_delay=0, a_time=t8 + 100 * m),
    ])  # fmt: skip
    out = run_node(
        """const f = core.decodeFeed(Uint8Array.from(input.bytes));
const arr = core.arrivalsAt(f, "87000002", input.now, 60);
const out = { arrivals: arr.map((a) => [a.train, a.plannedArr, a.state.knownDelay, a.originUic, a.destinationUic]),
  origin: core.arrivalsAt(f, "87000001", input.now, 60).length,
  busiest: core.busiestStations(f, input.now, 5, 60) };""",
        {"bytes": list(msg.SerializeToString()), "now": t8 + 30 * m},
        tmp_path,
    )
    # A arrives at S at 09:00 planned (7 min late so far); B starts at S, so it is no arrival there
    assert out["arrivals"] == [["100", t8 + 60 * m, 7, "87000001", "87000003"]]
    assert out["origin"] == 0  # a train's origin is not an arrival
    # within the next hour only S receives a train (A reaches 87000003 at 10:00, B 87000009 at 09:40)
    assert out["busiest"] == [["87000002", 1]]
