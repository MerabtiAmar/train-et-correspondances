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
