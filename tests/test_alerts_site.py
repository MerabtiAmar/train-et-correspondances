"""SNCF alerts on the site: browser decoding (parity with Python), kinds, matching, risk."""

# ruff: noqa: E501  (real alert texts and JavaScript snippets read better unwrapped)

from google.transit import gtfs_realtime_pb2
from test_demo_model import ROOT, needs_node, run_node

from tc.ingest.parse_alerts import alert_rows

FIXTURE = ROOT / "tests" / "fixtures" / "alerts.pb"
CORE = (ROOT / "site" / "app" / "core.mjs").as_uri()
ALERTS = (ROOT / "site" / "app" / "alerts.mjs").as_uri()
PLAN = (ROOT / "site" / "app" / "plan.mjs").as_uri()


@needs_node
def test_browser_decodes_alerts_like_the_collector(tmp_path):
    msg = gtfs_realtime_pb2.FeedMessage()
    msg.ParseFromString(FIXTURE.read_bytes())
    py = [
        [r["alert_id"], r["header_text"], r["description_text"],
         [p["start"] for p in r["active_periods"]],
         [e["trip_id"] for e in r["informed_entities"] if e["trip_id"]]]
        for r in alert_rows(msg, 0)
    ]  # fmt: skip
    out = run_node(
        f'import {{ decodeFeed }} from "{CORE}";\n'
        "const feed = decodeFeed(readFileSync(input.path));\n"
        "const out = feed.alerts.map((a) => [a.id, a.header, a.description, a.periods.map((p) => p.start), a.tripIds]);",
        {"path": str(FIXTURE)},
        tmp_path,
    )
    assert len(py) == 110
    assert out == py


@needs_node
def test_kinds_text_and_matching_by_train_and_day(tmp_path):
    day = 1796200000  # 2026-12-02 in Paris
    alerts = [
        {"id": "1", "periods": [{"start": day}], "tripIds": ["OCESN13151F"], "header": "Plus d'information :",
         "description": "<p>Le nombre important de trains en maintenance ne permet pas d'assurer la circulation de ce train.</p>"},
        {"id": "2", "periods": [{"start": day}], "tripIds": ["OCESN13151F"], "header": "Votre train est retardé", "description": None},
        {"id": "3", "periods": [{"start": day}], "tripIds": ["OCESN17771F"], "header": "17771 : les places sont limitées", "description": ""},
        {"id": "4", "periods": [{"start": day + 86400}], "tripIds": ["OCESN13151F"], "header": "Travaux", "description": ""},
    ]  # fmt: skip
    out = run_node(
        f'import * as A from "{ALERTS}";\n'
        "const index = A.indexAlerts({ timestamp: input.day, alerts: input.alerts });\n"
        "const pick = (train, day) => A.tripAlerts(index, { train, day }).map((a) => [a.id, a.kind, a.severe, a.text]);\n"
        "const out = { today: pick('13151', '20261202'), tomorrow: pick('13151', '20261203'),\n"
        "  info: pick('17771', '20261202'), none: pick('99999', '20261202'), noDay: A.tripAlerts(index, { train: '13151' }) };",
        {"alerts": alerts, "day": day},
        tmp_path,
    )
    assert out["today"] == [  # most serious first; a generic header is dropped from the text
        ["1", "suppression", True, "Le nombre important de trains en maintenance ne permet pas d'assurer la circulation de ce train."],
        ["2", "retard", True, "Votre train est retardé"],
    ]  # fmt: skip
    assert out["tomorrow"] == [["4", "travaux", True, "Travaux"]]  # same number, other day
    assert out["info"] == [["3", "info", False, "17771 : les places sont limitées"]]
    assert out["none"] == [] and out["noDay"] == []


@needs_node
def test_an_announced_cancellation_raises_the_connection_risk(tmp_path):
    from test_site_plan import RATES, TT

    out = run_node(
        f'import * as plan from "{PLAN}";\nimport * as A from "{ALERTS}";\n'
        """const tl = plan.loadTimetable(input.tt);
const [j] = plan.plan(tl, "87000001", "87000003", 450);
const at = tl.midnight + 6 * 3600;
const alert = (kind) => new Map([["200|20261202", [{ id: "x", kind, label: "", severe: true, text: "" }]]]);
const risk = (alerts) => plan.assess({ feed: null, spec: null, rates: input.rates, alerts, timetable: tl }, j, at).connections[0];
const out = { none: [risk(null).source, risk(null).risk], cancel: [risk(alert("suppression")).source, risk(alert("suppression")).risk],
  delay: [risk(alert("retard")).source, risk(alert("retard")).risk], cancelMiss: A.CANCEL_MISS };""",
        {"tt": TT, "rates": RATES},
        tmp_path,
    )
    assert out["none"] == ["history", 0.23]
    assert out["cancel"] == ["alert", out["cancelMiss"]] and out["cancelMiss"] == 0.68
    assert out["delay"] == ["history", 0.23]  # other kinds are shown, not used in the risk


@needs_node
def test_browser_reads_kinds_and_delays_like_the_training(tmp_path):
    import polars as pl

    from tc.ingest.reduce import Reducer
    from tc.learn.alert_features import alert_table
    from tc.store.schema import ALERTS_KEY, ALERTS_SCHEMA, rows_to_table

    msg = gtfs_realtime_pb2.FeedMessage()
    msg.ParseFromString(FIXTURE.read_bytes())
    reducer = Reducer(ALERTS_KEY)
    reducer.add_snapshot(alert_rows(msg, msg.header.timestamp))
    table = alert_table(pl.from_arrow(rows_to_table(reducer.rows(), ALERTS_SCHEMA)))
    py = sorted(table.select("train", "start_date", "alert_id", "kind", "delay_min").rows())
    out = run_node(
        f'import {{ decodeFeed }} from "{CORE}";\nimport {{ indexAlerts }} from "{ALERTS}";\n'
        "const index = indexAlerts(decodeFeed(readFileSync(input.path)));\n"
        "const out = [...index].flatMap(([key, items]) => items.map((a) => [...key.split('|'), a.id, a.kind, a.delayMin]));",
        {"path": str(FIXTURE)},
        tmp_path,
    )
    js = sorted(tuple(r) for r in out)
    assert len(py) > 100
    assert js == py
    kinds = {k for *_, k, _ in py}
    assert {"suppression", "retard"} <= kinds


def test_an_alert_seen_across_midnight_counts_in_both_archive_days():
    from datetime import UTC, datetime

    import polars as pl

    from tc.learn.alert_features import alert_table, known_at

    def ts(day, hour):
        return datetime(2026, 12, day, hour, tzinfo=UTC)

    version = {
        "alert_id": "9", "header_text": "Retard", "description_text": "Retard de 20 min.",
        "active_periods": [{"start": ts(1, 21), "end": None}],
        "informed_entities": [{"trip_id": "OCESN100F", "route_id": None, "stop_id": None}] * 2,
    }  # fmt: skip
    alerts = pl.DataFrame([
        {**version, "first_seen_ts": ts(1, 21), "last_seen_ts": ts(1, 22)},  # archive of day 1
        {**version, "first_seen_ts": ts(1, 23), "last_seen_ts": ts(2, 1)},  # archive of day 2
    ])  # fmt: skip
    table = alert_table(alerts)
    assert table.height == 2  # one row per archive day, the repeated entity counted once
    asked = [ts(1, 21), ts(2, 0), ts(2, 3)]
    pairs = pl.DataFrame({"train": ["100"] * 3, "start_date": ["20261201"] * 3, "train_b": ["7"] * 3,
                          "start_date_b": ["20261201"] * 3, "t_ask": asked})  # fmt: skip
    out = known_at(pairs, table, "t_ask")
    assert out["alert_delay_a"].to_list() == [1.0, 1.0, 0.0]
    assert out["alert_delay_min_a"].to_list() == [20.0, 20.0, None]
    assert out["alert_any_b"].to_list() == [0.0, 0.0, 0.0]
