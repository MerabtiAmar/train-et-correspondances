"""Page per train (site/train.html, app/train.mjs): runs, daily history, live summary, links."""

# ruff: noqa: E501  (JavaScript snippets read better unwrapped)

from datetime import timedelta

from test_demo_model import ROOT, needs_node, run_node
from test_punctuality import D0, history_rows, table, write_static

from tc.learn import punctuality as pu

SITE = ROOT / "site"
TRAIN = (SITE / "app" / "train.mjs").as_uri()


@needs_node
def test_train_page_reads_the_nightly_files(tmp_path):
    day = D0 + timedelta(days=28)
    write_static(tmp_path / "static", day)
    pu.write(table(history_rows()), tmp_path / "static", [day], tmp_path / "site")
    model = tmp_path / "site" / "model"
    tt = {
        "date": "20261218",
        "stations": ["87000001", "87000002", "87000003"],
        "cats": ["Train TER", "TGV INOUI"],
        "trips": [
            ["100", 0, [0, -1, 600, 1, 610, 612, 2, 630, -1]],
            ["200", 1, [1, -1, 700, 2, 720, -1]],
        ],
    }
    out = run_node(
        f'import * as T from "{TRAIN}";\n'
        """const meta = JSON.parse(readFileSync(input.meta, "utf8"));
const shard = JSON.parse(readFileSync(input.recent, "utf8"));
const days = T.recentOf(meta, shard, "100");
const run = (cancelled) => ({ cancelled, stops: [
  { uic: "A", actual: 100, delayMin: 3, skipped: false }, { uic: "X", skipped: true },
  { uic: "B", actual: 200, delayMin: 6, skipped: false }, { uic: "C", actual: 300, delayMin: 8, skipped: false }] });
const out = {
  runs: T.runsOf(input.tt, "100"), none: T.runsOf(input.tt, "999"),
  numbers: ["TGV 06611", " n° 891401 ", "abc", null, "985120531"].map(T.trainNumberOf),
  next: T.nextDays("20261231"), dayText: T.dayText("2026-11-20"), dayText2: T.dayText("20261218"),
  first: days[0], last: days.at(-1), n: days.length, unknown: T.recentOf(meta, shard, "424242"),
  sentence: T.recentSentence(days), unseen: T.recentSentence([{ date: "2026-11-20", v: null }]),
  classes: [null, -2, -1, 0, 4, 5, 14, 15].map(T.dayClass),
  outcomes: [null, -1, -2, 3, 12].map(T.dayOutcome),
  live: [50, 150, 400].map((now) => T.liveSummary(run(false), now)), cancelled: T.liveSummary(run(true), 150),
  stops: [...T.liveStops(run(false))],
};""",
        {"meta": str(model / "punctuality.json"), "recent": str(model / "recent" / f"{100 % pu.SHARDS}.json"), "tt": tt},
        tmp_path,
    )  # fmt: skip
    assert out["runs"] == [{"train": "100", "category": "Train TER", "day": "20261218", "stops": [
        {"uic": "87000001", "arr": -1, "dep": 600}, {"uic": "87000002", "arr": 610, "dep": 612},
        {"uic": "87000003", "arr": 630, "dep": -1}]}]  # fmt: skip
    assert out["none"] == [] and out["numbers"] == ["6611", "891401", None, None, None]
    assert out["next"] == ["20270101", "20270102"]
    assert out["dayText"] == "ven. 20 nov." and out["dayText2"] == "ven. 18 déc."
    assert out["n"] == 28 and out["unknown"] is None
    assert out["first"] == {"date": D0.isoformat(), "v": 20}
    assert out["last"] == {"date": (D0 + timedelta(days=27)).isoformat(), "v": 1}
    assert out["sentence"] == "Vu 28 jours sur 28 : à l'heure 14 fois, gros retard 14 fois."
    assert out["unseen"] == "Pas vu ce jour-là."
    assert out["classes"] == [None, "x", "x", "ok", "ok", "late", "late", "bad"]
    assert out["outcomes"][1:] == [
        "supprimé",
        "supprimé avant son terminus",
        "à l'heure",
        "petit retard : 12 min à l'arrivée",
    ]
    assert out["live"] == [
        {"kind": "running", "uic": "A", "delay": 3, "first": True},
        {"kind": "running", "uic": "B", "delay": 6, "first": False},
        {"kind": "arrived", "uic": "C", "delay": 8},
    ]
    assert out["cancelled"] == {"kind": "cancelled"}
    assert out["stops"] == [
        ["A", {"delay": 3}],
        ["X", {"skipped": True}],
        ["B", {"delay": 6}],
        ["C", {"delay": 8}],
    ]


def test_journeys_and_pages_link_the_train_page():
    ui = (SITE / "app" / "ui.mjs").read_text(encoding="utf-8")
    assert 'href: trainPage(".", leg.trip, leg.from, leg.to)' in ui and "calendarRow(j, tl)" in ui
    assert 'href="train"' in (SITE / "index.html").read_text(encoding="utf-8")
    page = (SITE / "train.html").read_text(encoding="utf-8")
    assert 'src="app/trainpage.mjs"' in page and 'href="mentions"' in page
    js = (SITE / "app" / "trainpage.mjs").read_text(encoding="utf-8")
    assert "startAnalytics()" in js
    # every file the page fetches is written by the nightly job
    for path in (
        "geo/stations.json",
        "model/punctuality.json",
        "model/punctuality/${k}.json",
        "model/recent/${k}.json",
        "geo/timetable-${d}.json",
    ):
        assert path in js, path


def test_robots_points_to_the_sitemap():
    robots = (SITE / "robots.txt").read_text(encoding="utf-8")
    assert f"Sitemap: {pu.SITE_URL}/sitemap.xml" in robots
