"""Journey planner and station search of the site (site/app/plan.mjs), run with node."""

from datetime import UTC, datetime
from pathlib import Path

from test_demo_model import ROOT, needs_node, run_node

PLAN = (ROOT / "site" / "app" / "plan.mjs").as_uri()
GAPS = list(range(5, 31))
TT = {
    "date": "20261202",
    "stations": ["87000001", "87000002", "87000003", "87000004"],
    "cats": ["Train TER", "TGV INOUI"],
    "trips": [
        ["100", 0, [0, -1, 480, 1, 540, 542, 3, 600, -1]],  # A 08:00 -> X 09:00 -> E 10:00
        ["200", 0, [1, -1, 552, 2, 600, -1]],  # X 09:12 -> D 10:00 (12 min after 100)
        ["300", 1, [0, -1, 510, 2, 630, -1]],  # A 08:30 -> D 10:30 direct
        ["400", 0, [1, -1, 542, 2, 590, -1]],  # X 09:02 -> D 09:50: 2 min after 100, too short
    ],
}
STATIONS = {
    "87000001": ["Saint-Pierre-des-Corps", 47.386, 0.723],
    "87000002": ["Paris Gare de Lyon", 48.844, 2.374],
    "87000003": ["Évry Courcouronnes", 48.624, 2.428],
    "87000004": ["Lyon Part Dieu", 45.760, 4.859],
}
RATES = {
    "gaps": GAPS,
    "transfer_min": 3,
    "rates": {
        "*": [0.2] * len(GAPS),
        "Train TER": [round(0.3 - 0.01 * i, 2) for i in range(len(GAPS))],
    },
}


def node(script: str, tmp_path: Path, **payload) -> dict:
    head = f'import * as plan from "{PLAN}";\n'
    return run_node(head + script, payload, tmp_path)


@needs_node
def test_plan_finds_one_change_and_direct_and_skips_short_connections(tmp_path):
    out = node(
        """const tl = plan.loadTimetable(input.tt);
const fmt = (j) => [j.dep, j.arr, j.legs.map((l) => l.trip.train), j.gap ?? null];
const out = { early: plan.plan(tl, "87000001", "87000003", 450).map(fmt),
  late: plan.plan(tl, "87000001", "87000003", 485).map(fmt),
  same: plan.plan(tl, "87000001", "87000001", 450).length };""",
        tmp_path,
        tt=TT,
    )
    assert out["early"] == [[480, 600, ["100", "200"], 12], [510, 630, ["300"], None]]
    assert out["late"] == [[510, 630, ["300"], None]]
    assert out["same"] == 0


@needs_node
def test_station_search_is_forgiving_and_nearest_station(tmp_path):
    out = node(
        """const idx = plan.stationIndex(input.stations, input.tt);
const names = (q) => plan.searchStations(idx, q).map((s) => s.name);
const out = { st: names("st pierre"), lyon: names("gare lyon"), evry: names("evry"), none: names("zzz"),
  near: plan.nearestStation(idx, 48.85, 2.36).name };""",
        tmp_path,
        tt=TT,
        stations=STATIONS,
    )
    assert out["st"] == ["Saint-Pierre-des-Corps"]
    assert out["lyon"] == ["Paris Gare de Lyon"]  # every typed word must match a word start
    assert out["evry"] == ["Évry Courcouronnes"]
    assert out["none"] == []
    assert out["near"] == "Paris Gare de Lyon"


@needs_node
def test_paris_midnight_winter_and_summer(tmp_path):
    out = node(
        'const out = [plan.parisMidnight("20261202"), plan.parisMidnight("20260715")];', tmp_path
    )
    assert out[0] == int(datetime(2026, 12, 1, 23, 0, tzinfo=UTC).timestamp())
    assert out[1] == int(datetime(2026, 7, 14, 22, 0, tzinfo=UTC).timestamp())


@needs_node
def test_history_risk_reliability_and_words(tmp_path):
    out = node(
        """const tl = plan.loadTimetable(input.tt);
const [j] = plan.plan(tl, "87000001", "87000003", 450);
const ctx = { feed: null, spec: null, rates: input.rates, timetable: tl };
const a = plan.assess(ctx, j, tl.midnight + 7 * 3600);
const out = { risk: a.connections[0].risk, source: a.connections[0].source, rel: a.reliability,
  words: [0.01, 0.18, 0.7, 1].map(plan.riskWords), label: plan.reliabilityLabel(0.8) };""",
        tmp_path,
        tt=TT,
        rates=RATES,
    )
    assert out["source"] == "history"
    assert out["risk"] == 0.23  # TER, 12 min gap -> index 7
    assert abs(out["rel"] - 0.77) < 1e-9
    assert out["words"] == [
        "très rarement ratée",
        "ratée environ 1 fois sur 6",
        "probablement ratée (70 %)",
        "impossible",
    ]
    assert out["label"] == ["Assez fiable", "mid"]


def test_every_class_used_by_the_page_script_is_styled():
    """Guards against losing CSS rules when editing index.html (it happened once)."""
    import re

    ui = (ROOT / "site" / "app" / "ui.mjs").read_text(encoding="utf-8")
    html = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
    css = html[html.index("<style>") : html.index("</style>")]
    used = set()
    for attr in re.findall(r'class: "([^"$]+)"', ui):
        used.update(attr.split())
    for attr in re.findall(r"class: `([^`]+)`", ui):  # dynamic: keep the literal words
        used.update(w for w in re.sub(r"\$\{[^}]*\}", " ", attr).split())
    missing = sorted(c for c in used if not re.search(rf"\.{re.escape(c)}\b", css))
    assert not missing, f"classes without CSS rule: {missing}"
