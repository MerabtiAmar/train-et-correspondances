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
def test_cities_group_the_stations_named_after_them(tmp_path):
    stations = {
        "1": ["Paris Est", 48.8768, 2.3592],
        "2": ["Paris Gare de Lyon Hall 1 - 2", 48.8443, 2.3743],
        "3": ["Valence Ville", 44.9282, 4.8930],
        "4": ["Valence TGV Rhône-Alpes Sud", 44.9914, 4.9783],  # 10 km away: same city
        "5": ["Valence d'Agen", 44.1100, 0.8900],  # another town, far away
        "6": ["Nice-Ville", 43.7046, 7.2619],
        "7": ["Nice Riquier", 43.7040, 7.2880],
        "8": ["Clermont-Ferrand", 45.7790, 3.1000],
        "9": ["Clermont la Pardieu", 45.7660, 3.1250],
        "10": ["Le Mans", 47.9950, 0.1920],
        "11": ["Le Creusot TGV", 46.7650, 4.4990],
    }
    trips = [[str(i), 0, [i - 1, -1, 480 + i]] for i in range(1, 12)]
    trips += [["99", 0, [1, -1, 500]]] * 3  # Gare de Lyon busier than Paris Est
    trips += [["98", 0, [7, -1, 500]]] * 3  # and Clermont-Ferrand than Clermont la Pardieu
    tt = {"date": "20261202", "stations": list(stations), "cats": ["Train TER"], "trips": trips}
    out = node(
        """const idx = plan.stationIndex(input.stations, input.tt);
const cities = Object.fromEntries(idx.filter((s) => s.city).map((s) => [s.name, plan.uicsOf(s)]));
const out = { cities, first: plan.searchStations(idx, "paris")[0].uic, near: plan.nearestStation(idx, 48.85, 2.37).uic,
  one: plan.uicsOf(idx.find((s) => s.uic === "1")),
  names: ["Paris Gare de Lyon Hall 1 - 2", "Le Creusot TGV", "Mâcon - Loché TGV", "Nice-Ville", "Dijon",
    "Saint-Gervais-les-Bains-Le Fayet"].map(plan.cityOf) };""",
        tmp_path,
        stations=stations,
        tt=tt,
    )
    assert out["cities"] == {
        "Paris": ["2", "1"],  # busiest first: the planner prefers it
        "Valence": ["3", "4"],
        "Nice": ["6", "7"],
        "Clermont-Ferrand": ["8", "9"],  # "Clermont la Pardieu" is in Clermont-Ferrand
    }
    assert out["first"] == "@paris"  # the city comes first in the suggestions
    assert out["near"] == "2"  # never a city
    assert out["one"] == ["1"]
    assert out["names"] == [
        "Paris",
        "Le Creusot",
        "Mâcon",
        "Nice",
        "Dijon",
        "Saint-Gervais-les-Bains",
    ]


@needs_node
def test_plan_from_and_to_a_city_picks_its_stations(tmp_path):
    est, lyon, dijon, porte = "87113001", "87686006", "87713040", "87713412"
    stations = {
        est: ["Paris Est", 48.8768, 2.3592],
        lyon: ["Paris Gare de Lyon", 48.8443, 2.3743],
        dijon: ["Dijon", 47.3233, 5.0273],
        porte: ["Dijon Porte Neuve", 47.3260, 5.0480],
    }
    idf = {
        "stations": [est, lyon],
        "links": [[0, 1, "en métro", [30] * 24], [1, 0, "en métro", [30] * 24]],
    }
    tt = {
        "date": "20261202",
        "stations": [est, lyon, dijon, porte],
        "cats": ["TGV INOUI", "Train TER"],
        "trips": [
            [
                "6703",
                0,
                [1, -1, 560, 3, 650, 652, 2, 656, -1],
            ],  # Gare de Lyon -> Porte Neuve -> Dijon
            ["17000", 1, [0, -1, 600, 1, 620, 622, 2, 760, -1]],  # Est -> Gare de Lyon -> Dijon
        ],
    }
    out = node(
        """const tl = plan.loadTimetable(input.tt, plan.stationTransfers(input.stations, input.idf));
const fmt = (j) => [j.dep, j.arr, j.legs.map((l) => [l.trip.train, l.trip.stops[l.from].uic, l.trip.stops[l.to].uic]), j.startWalk?.from ?? null];
const ids = input.ids;
const paris = [ids.lyon, ids.est], dijon = [ids.dijon, ids.porte];
const out = { city: plan.plan(tl, paris, dijon, 480).map(fmt), station: plan.plan(tl, ids.est, dijon, 480).map(fmt),
  porte: plan.plan(tl, paris, [ids.porte, ids.dijon], 480).map(fmt), same: plan.plan(tl, paris, [ids.est], 480).length };""",
        tmp_path,
        stations=stations,
        idf=idf,
        tt=tt,
        ids={"est": est, "lyon": lyon, "dijon": dijon, "porte": porte},
    )
    # from Paris: straight from Gare de Lyon (no metro); the TGV goes on to Dijon, the busiest
    # station of the city, after Porte Neuve; the TER is boarded at Gare de Lyon, not Paris Est
    assert out["city"] == [
        [560, 656, [["6703", lyon, dijon]], None],
        [622, 760, [["17000", lyon, dijon]], None],
    ]
    # from Paris Est only: the metro to Gare de Lyon first (30 + 5 min)
    assert out["station"][0] == [525, 656, [["6703", lyon, dijon]], est]
    # Porte Neuve first in the list: get off there
    assert out["porte"][0] == [560, 650, [["6703", lyon, porte]], None]
    assert out["same"] == 0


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
  words: [0.01, 0.06, 0.18, 0.7, 1].map(plan.riskWords), label: plan.reliabilityLabel(0.8) };""",
        tmp_path,
        tt=TT,
        rates=RATES,
    )
    assert out["source"] == "history"
    assert out["risk"] == 0.23  # TER, 12 min gap -> index 7
    assert abs(out["rel"] - 0.77) < 1e-9
    assert out["words"] == [
        "très rarement ratée",
        "ratée 1 fois sur 15",
        "ratée 2 fois sur 10",
        "probablement ratée (7 fois sur 10)",
        "impossible",
    ]
    assert out["label"] == ["Assez fiable", "late"]


# A 08:00 -> B 09:00, B 09:10 -> C 10:00, C 10:10 -> D 11:00: two changes of 10 min.
# Train 40 leaves B 3 min after 10 arrives: below the 5-min minimum, never used.
TT_MULTI = {
    "date": "20261202",
    "stations": ["87000001", "87000002", "87000003", "87000004"],
    "cats": ["Train TER"],
    "trips": [
        ["10", 0, [0, -1, 480, 1, 540, -1]],
        ["20", 0, [1, -1, 550, 2, 600, -1]],
        ["30", 0, [2, -1, 610, 3, 660, -1]],
        ["40", 0, [1, -1, 543, 2, 580, -1]],
    ],
}


def _with_trip(tt: dict, trip: list) -> dict:
    return {**tt, "trips": [*tt["trips"], trip]}


@needs_node
def test_plan_chains_up_to_three_trains_and_prefers_fewer_changes(tmp_path):
    # same first train, but train 10 also runs on to D (11:15): 15 min later, no change
    slower_direct = {
        **TT_MULTI,
        "trips": [["10", 0, [0, -1, 480, 1, 540, 541, 3, 675, -1]], *TT_MULTI["trips"][1:]],
    }
    out = node(
        """const fmt = (j) => [j.dep, j.arr, j.legs.map((l) => l.trip.train), j.gaps];
const run = (tt, max) => plan.plan(plan.loadTimetable(tt), "87000001", "87000004", 450, 6, max).map(fmt);
const out = { multi: run(input.multi), capped: run(input.multi, 2), fewer: run(input.fewer) };""",
        tmp_path,
        multi=TT_MULTI,
        fewer=slower_direct,
    )
    assert out["multi"] == [[480, 660, ["10", "20", "30"], [10, 10]]]
    assert out["capped"] == []  # needs 3 trains
    assert out["fewer"] == [[480, 675, ["10"], []]]


@needs_node
def test_plan_has_no_practical_cap_and_each_change_costs_20_minutes(tmp_path):
    # five trains in a row, 10-min changes: S0 08:00 -> S5 10:20
    chain = {
        "date": "20261202",
        "stations": [f"8700001{i}" for i in range(6)],
        "cats": ["Train TER"],
        "trips": [
            [str(i + 1), 0, [i, -1, 480 + 30 * i, i + 1, 500 + 30 * i, -1]] for i in range(5)
        ],
    }

    def first_runs_on_to_s5(arrival: int) -> dict:  # train 1 also reaches S5 without change
        return {
            **chain,
            "trips": [["1", 0, [0, -1, 480, 1, 500, 501, 5, arrival, -1]], *chain["trips"][1:]],
        }

    out = node(
        """const fmt = (j) => [j.dep, j.arr, j.legs.map((l) => l.trip.train)];
const run = (tt, max) => plan.plan(plan.loadTimetable(tt), "87000010", "87000015", 450, 6, max).map(fmt);
const out = { chain: run(input.chain), capped: run(input.chain, 4),
  slowDirect: run(input.d690), slowerDirect: run(input.d710) };""",
        tmp_path,
        chain=chain,
        d690=first_runs_on_to_s5(690),  # 70 min later, 4 changes fewer: 690 < 620 + 4 x 20
        d710=first_runs_on_to_s5(710),  # 90 min later: the 4 changes are worth it
    )
    five = [480, 620, ["1", "2", "3", "4", "5"]]
    assert out["chain"] == [five]
    assert out["capped"] == []
    assert out["slowDirect"] == [[480, 690, ["1"]]]
    assert out["slowerDirect"] == [five]


@needs_node
def test_plan_crosses_midnight_with_the_next_days_timetable(tmp_path):
    today = _with_trip(TT_MULTI, ["80", 0, [0, -1, 1410, 1, 1430, -1]])  # A 23:30 -> B 23:50
    tomorrow = {
        **TT_MULTI,
        "date": "20261203",
        "trips": [
            ["90", 0, [1, -1, 5, 3, 45, -1]],  # B 00:05 -> D 00:45
            ["70", 0, [0, -1, 20, 3, 90, -1]],  # A 00:20 -> D 01:30
        ],
    }
    out = node(
        """const tl = plan.combineTimetables(plan.loadTimetable(input.today), plan.loadTimetable(input.tomorrow));
const fmt = (j) => [j.dep, j.arr, j.legs.map((l) => l.trip.train), j.gaps];
const out = { journeys: plan.plan(tl, "87000001", "87000004", 1400).map(fmt),
  alone: plan.plan(plan.loadTimetable(input.today), "87000001", "87000004", 1400).length,
  ids: new Set(tl.trips.map((t) => t.id)).size === tl.trips.length };""",
        tmp_path,
        today=today,
        tomorrow=tomorrow,
    )
    assert out["journeys"] == [[1410, 1485, ["80", "90"], [15]], [1460, 1530, ["70"], []]]
    assert out["alone"] == 0
    assert out["ids"]


@needs_node
def test_station_changes_on_foot_and_across_paris(tmp_path):
    stations = {
        "87000001": ["Quimper", 48.0, -4.1],
        "87000002": ["Gare X", 46.0, 2.0],
        "87000005": ["Gare X Ville", 46.0027, 2.0],  # 300 m away: 8 + 12 * 0.3 = 12 min on foot
        "87000004": ["Annecy", 45.9, 6.1],
        "87113001": ["Paris Est", 48.8768, 2.3592],
        "87547000": ["Paris Austerlitz", 48.8424, 2.3653],  # 3.9 km: 25 + 4 * 3.9 = 40 min by metro
        "87000009": ["Ville Lointaine", 46.03, 2.0],  # 3.3 km from Gare X, not Paris: no link
    }
    tt = {
        "date": "20261202",
        "stations": ["87000001", "87000002", "87000005", "87000004"],
        "cats": ["Train TER"],
        "trips": [
            ["10", 0, [0, -1, 480, 1, 540, -1]],  # Quimper 08:00 -> Gare X 09:00
            [
                "20",
                0,
                [2, -1, 560, 3, 600, -1],
            ],  # Gare X Ville 09:20 -> Annecy: 12 min walk + 8 min margin
            ["30", 0, [2, -1, 555, 3, 590, -1]],  # 09:15: 3 min margin after the walk, too short
        ],
    }
    out = node(
        """const tr = plan.stationTransfers(input.stations);
const tl = plan.loadTimetable(input.tt, tr);
const [j] = plan.plan(tl, "87000001", "87000004", 450);
const ctx = { feed: null, spec: null, rates: input.rates, timetable: tl };
const [c] = plan.assess(ctx, j, tl.midnight).connections;
const out = { links: Object.fromEntries([...tr].map(([k, v]) => [k, v.map(([u, m, mode]) => [u, m, mode])])),
  journey: [j.dep, j.arr, j.legs.map((l) => l.trip.train), j.gaps, j.legs[1].walk],
  conn: [c.uic, c.toUic, c.gap, c.walk.min],
  without: plan.plan(plan.loadTimetable(input.tt), "87000001", "87000004", 450).length };""",
        tmp_path,
        stations=stations,
        tt=tt,
        rates=RATES,
    )
    assert out["links"] == {
        "87000002": [["87000005", 12, "à pied"]],
        "87000005": [["87000002", 12, "à pied"]],
        "87547000": [["87113001", 40, "en métro"]],
        "87113001": [["87547000", 40, "en métro"]],
    }
    assert out["journey"] == [480, 600, ["10", "20"], [8], {"min": 12, "mode": "à pied"}]
    assert out["conn"] == ["87000002", "87000005", 8, 12]  # risk computed on the margin left
    assert out["without"] == 0


@needs_node
def test_ile_de_france_crossing_times_depend_on_the_hour(tmp_path):
    stations = {
        "87000001": ["Origine", 47.0, 1.0],
        "87113001": ["Paris Est", 48.8768, 2.3592],
        "87547000": ["Paris Austerlitz", 48.8424, 2.3653],
        "87000004": ["Destination", 45.0, 4.0],
    }
    hours = [None] * 24
    hours[9] = 30  # arriving at Paris Est between 09:00 and 09:59: 30 min to Austerlitz
    idf = {"stations": ["87113001", "87547000"], "links": [[0, 1, "en métro 5", hours]]}

    def tt(arrival: int) -> dict:  # origin -> Paris Est at `arrival`; Austerlitz 09:40 -> D
        return {
            "date": "20261202",
            "stations": ["87000001", "87113001", "87547000", "87000004"],
            "cats": ["Train TER"],
            "trips": [["10", 0, [0, -1, 480, 1, arrival, -1]], ["20", 0, [2, -1, 580, 3, 640, -1]]],
        }

    out = node(
        """const go = (tt, idf) => plan.plan(plan.loadTimetable(tt, plan.stationTransfers(input.stations, idf)),
  "87000001", "87000004", 450).map((j) => [j.legs.map((l) => l.trip.train), j.gaps, j.legs[1]?.walk]);
const links = (idf) => [...plan.stationTransfers(input.stations, idf).get("87113001") ?? []].map(([u, m, mode]) => [u, mode]);
const out = { at0900: go(input.at0900, input.idf), at0850: go(input.at0850, input.idf),
  withIdf: links(input.idf), withoutIdf: links(null) };""",
        tmp_path,
        stations=stations,
        idf=idf,
        at0900=tt(540),
        at0850=tt(530),
    )
    assert out["at0900"] == [[["10", "20"], [10], {"min": 30, "mode": "en métro 5"}]]
    assert out["at0850"] == []  # 08:xx: no crossing time published for that hour
    assert out["withIdf"] == [["87547000", "en métro 5"]]  # nightly times replace the rough rule
    assert out["withoutIdf"] == [["87547000", "en métro"]]


@needs_node
def test_journeys_without_train_or_starting_or_ending_with_a_station_change(tmp_path):
    nord, mont, far, side = "87000021", "87000022", "87000023", "87000024"
    stations = {
        nord: ["Paris Nord", 48.880, 2.355],
        mont: ["Paris Montparnasse", 48.841, 2.320],  # 5 km: no walking link, metro only
        far: ["Bordeaux", 44.826, -0.556],
        side: ["Creil", 49.264, 2.474],
    }
    idf = {
        "stations": [nord, mont],
        "links": [[0, 1, "en métro 4", [39] * 24], [1, 0, "en métro 4", [39] * 24]],
    }
    tt = {
        "date": "20261202",
        "stations": [nord, mont, far, side],
        "cats": ["Train TER"],
        "trips": [
            ["x", 0, [0, -1, 490, 3, 520, -1]],  # Nord 08:10 -> Creil, then back:
            ["y", 0, [3, -1, 530, 1, 580, -1]],  # Creil -> Montparnasse 09:40: a 90-min detour
            ["t", 0, [1, -1, 570, 2, 660, -1]],  # Montparnasse 09:30 -> Bordeaux 11:00
            ["u", 0, [2, -1, 360, 0, 420, -1]],  # Bordeaux 06:00 -> Nord 07:00
        ],
    }
    out = node(
        """const tl = plan.loadTimetable(input.tt, plan.stationTransfers(input.stations, input.idf));
const fmt = (j) => ({ dep: j.dep, arr: j.arr, trains: j.legs.map((l) => l.trip.train), crossing: j.crossing ?? null,
  start: j.startWalk ?? null, end: j.endWalk ?? null });
const ids = input.ids;
const out = { across: plan.plan(tl, ids.nord, ids.mont, 480).map(fmt),
  startBy: plan.plan(tl, ids.nord, ids.far, 480).map(fmt), endBy: plan.plan(tl, ids.far, ids.mont, 300).map(fmt) };""",
        tmp_path,
        tt=tt,
        stations=stations,
        idf=idf,
        ids={"nord": nord, "mont": mont, "far": far},
    )
    metro = {"min": 39, "mode": "en métro 4"}
    # straight by metro; the train detour (08:10 -> 09:40) is slower than the metro: dropped
    assert out["across"] == [
        {"dep": 480, "arr": 519, "trains": [], "crossing": {**metro, "from": nord, "to": mont},
         "start": None, "end": None}
    ]  # fmt: skip
    # metro first, leaving 39 + 5 min before the 09:30 train
    assert out["startBy"] == [
        {"dep": 526, "arr": 660, "trains": ["t"], "crossing": None,
         "start": {**metro, "from": nord, "to": mont}, "end": None}
    ]  # fmt: skip
    # train to Paris Nord, then the metro to Montparnasse
    assert out["endBy"] == [
        {"dep": 360, "arr": 459, "trains": ["u"], "crossing": None, "start": None,
         "end": {**metro, "from": nord, "to": mont}}
    ]  # fmt: skip


@needs_node
def test_journeys_from_and_to_ile_de_france_stations_without_sncf_train(tmp_path):
    nord, far, area = "87000021", "87000023", "IDFM:71517"
    stations = {nord: ["Paris Nord", 48.880, 2.355], far: ["Lille", 50.63, 3.07]}
    hours = "!" * 6 + chr(35 + 25) * 18  # 25 min from 06:00, nothing before
    access = {
        "areas": [area],
        "hubs": [nord],
        "modes": ["en RER B"],
        "to": [[0, 0, 0, hours]],  # area -> Paris Nord
        "from": [[0, 0, 0, hours]],  # Paris Nord -> area
    }
    areas = [[area, "Châtelet - Les Halles", 48.862, 2.346, "RER A · RER B", 2000]]
    tt = {
        "date": "20261202",
        "stations": [nord, far],
        "cats": ["TGV INOUI"],
        "trips": [["out", 0, [0, -1, 540, 1, 600, -1]], ["back", 0, [1, -1, 360, 0, 420, -1]]],
    }
    out = node(
        """const tl = plan.loadTimetable(input.tt, plan.stationTransfers(input.stations));
const idx = plan.stationIndex(input.stations, input.tt, input.areas);
const hit = plan.searchStations(idx, "chatelet halles")[0];
const links = plan.accessLinks(input.access, [input.ids.area]);
const t2 = plan.withLinks(tl, links);
const fmt = (j) => ({ dep: j.dep, arr: j.arr, trains: j.legs.map((l) => l.trip.train),
  start: j.startWalk?.to ?? null, end: j.endWalk?.from ?? null });
const out = { hit: [hit.uic, hit.name, hit.idf, hit.lines, hit.weight], nLinks: links.length,
  hours: links[0][2].slice(5, 7), cachedUntouched: tl.transfers.has(input.ids.area),
  leave: plan.plan(t2, input.ids.area, input.ids.far, 480).map(fmt),
  reach: plan.plan(t2, input.ids.far, input.ids.area, 300).map(fmt) };""",
        tmp_path,
        tt=tt,
        stations=stations,
        areas=areas,
        access=access,
        ids={"area": area, "far": far},
    )
    assert out["hit"] == [area, "Châtelet - Les Halles", True, "RER A · RER B", 200]
    assert out["nLinks"] == 2 and out["hours"] == [None, 25]
    assert out["cachedUntouched"] is False  # links are added to a copy for this search only
    # RER B to Paris Nord 25 min + 5 min margin before the 09:00 train
    assert out["leave"] == [{"dep": 510, "arr": 600, "trains": ["out"], "start": nord, "end": None}]
    # train to Paris Nord at 07:00, then RER B
    assert out["reach"] == [
        {"dep": 360, "arr": 445, "trains": ["back"], "start": None, "end": nord}
    ]


@needs_node
def test_if_you_miss_a_connection_the_next_way_to_the_destination(tmp_path):
    a, x, y, d = "87000001", "87000002", "87000003", "87000004"
    tt = {
        "date": "20261202",
        "stations": [a, x, y, d],
        "cats": ["Train TER"],
        "trips": [
            ["100", 0, [0, -1, 480, 1, 540, -1]],  # A 08:00 -> X 09:00
            ["200", 0, [1, -1, 552, 3, 600, -1]],  # X 09:12 -> D 10:00: the connection
            ["500", 0, [1, -1, 600, 3, 650, -1]],  # X 10:00 -> D 10:50: next direct train
            ["600", 0, [1, -1, 570, 2, 590, -1]],  # X 09:30 -> Y, Y 09:50 -> D 11:00: earlier
            ["700", 0, [2, -1, 595, 3, 660, -1]],  #   departure but later arrival
        ],
    }
    alone = {**tt, "trips": tt["trips"][:2]}
    out = node(
        """const go = (tt) => {
  const tl = plan.loadTimetable(tt);
  const [j] = plan.plan(tl, input.a, input.d, 450).filter((o) => o.legs.length === 2);
  const b = plan.missedPlan(tl, j, 0, input.d);
  return b && [b.legs.map((l) => l.trip.train), b.arr, b.arr - j.arr];
};
const out = { next: go(input.tt), none: go(input.alone) };""",
        tmp_path,
        tt=tt,
        alone=alone,
        a=a,
        d=d,
    )
    assert out["next"] == [["500"], 650, 50]  # arrives 10:50 instead of 10:00
    assert out["none"] is None


@needs_node
def test_expected_time_lost_weights_each_miss_by_its_consequence(tmp_path):
    # the owner's example: Lyon 13 % to miss, then +2 h 57; Narbonne 27 %, then only +4 min
    out = node(
        """const j = { arr: 953, connections: [{ risk: 0.13 }, { risk: 0.27 }] };
const r = (x) => Math.round(x * 100) / 100;
const a = plan.expectedLoss(j, [{ arr: 953 + 177 }, { arr: 953 + 4 }]);
const b = plan.expectedLoss(j, [{ arr: 953 + 177 }, null]);
const out = { total: r(a.total), parts: a.parts.map(r), atLeast: a.atLeast, noPlanB: [r(b.parts[1]), b.atLeast] };""",
        tmp_path,
    )
    assert out["parts"] == [23.01, 0.94]  # Lyon costs 23 min on average, Narbonne < 1 min
    assert out["total"] == 23.95 and out["atLeast"] is False
    assert out["noPlanB"] == [56.38, True]  # 0.87 x 0.27 x 240 min: nothing within 4 h


@needs_node
def test_booking_time_model_features_match_python_and_fall_back_when_disabled(tmp_path):
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    import polars as pl

    from tc.learn import plan_model as pm

    # A: origin 07:00, X 09:00; B: origin 08:30, X 09:12 -> D (Paris time, 2026-12-02)
    paris = ZoneInfo("Europe/Paris")
    at = lambda h, m: datetime(2026, 12, 2, h, m, tzinfo=paris).astimezone(UTC)  # noqa: E731
    day = date(2026, 12, 2)
    pair = pl.DataFrame({
        "service_date": [day], "start_date": [day], "uic": ["87000002"], "trip": ["a"], "train": ["100"],
        "category": ["Train TER"], "t": [at(9, 0)], "start_date_b": [day], "trip_b": ["b"],
        "train_b": ["200"], "category_b": ["TGV INOUI"], "t_b": [at(9, 12)], "gap": [12.0], "held": [True],
    })  # fmt: skip
    firsts = pl.DataFrame({
        "start_date": [day, day], "trip_id": ["a", "b"], "planned_dep": [at(7, 0), at(8, 30)],
        "is_first": [True, True],
    })  # fmt: skip
    rates = {"station": {"87000002": 0.2}, "train_a": {}, "train_b": {"200": 0.1},
             "cat_a": {"Train TER": 0.12}, "cat_b": {}}  # fmt: skip
    py = pm.apply_rates(pm.with_basic_features(pair, firsts), rates).row(0, named=True)
    tt = {
        "date": "20261202",
        "stations": ["87000001", "87000002", "87000004", "87000003"],
        "cats": ["Train TER", "TGV INOUI"],
        "trips": [
            ["100", 0, [0, -1, 420, 1, 540, -1]],
            ["200", 1, [3, -1, 510, 1, 551, 552, 2, 640, -1]],
        ],
    }
    # one tree: busy station (rate > 0.15) -> raw 0 (p = 0.5), else raw -2; identity calibration
    tree = {
        "f": pm.FEATURES.index("station"),
        "t": 0.15,
        "d": True,
        "m": "None",
        "l": {"v": -2},
        "r": {"v": 0},
    }
    model = {"enabled": True, "features": pm.FEATURES, "gap_range": [5, 30], "rates": rates,
             "trees": [tree], "calibration": {"x": [0, 1], "y": [0, 1]}}  # fmt: skip
    out = node(
        """const tl = plan.loadTimetable(input.tt);
const [j] = plan.plan(tl, "87000001", "87000004", 400).filter((o) => o.legs.length === 2);
const arrEpoch = tl.midnight + 60 * 540;
const f = plan.planFeatures(input.model, j.legs[0], j.legs[1], 12, arrEpoch);
const ctx = (m) => ({ feed: null, spec: null, rates: input.rates, plan: m, timetable: tl });
const on = plan.assess(ctx(input.model), j, tl.midnight).connections[0];
const off = plan.assess(ctx({ ...input.model, enabled: false }), j, tl.midnight).connections[0];
const out = { f: input.features.map((k) => f[k]), on: [on.source, on.risk], off: [off.source, off.risk],
  longGap: plan.planFeatures(input.model, j.legs[0], j.legs[1], 95, arrEpoch).gap };""",
        tmp_path,
        tt=tt,
        model=model,
        rates=RATES,
        features=pm.FEATURES,
    )
    assert out["f"] == [py[k] for k in pm.FEATURES]  # same numbers in the browser and in Python
    assert out["f"][:4] == [12.0, 9.0, 120.0, 42.0]  # gap, hour, run_a, run_b
    assert out["on"] == ["model", 0.5]
    assert out["off"] == ["history", 0.23]  # rate table: TER, 12 min
    assert out["longGap"] == 30  # gaps beyond the training range are clamped


@needs_node
def test_live_run_matches_the_planned_day_not_just_the_train_number(tmp_path):
    out = node(
        """const t0 = plan.parisMidnight("20261202");
const at = (m) => t0 + 60 * m;
const feed = { trips: [{ tripId: "OCESN10F1187_F:TER:FR:Line::x", rel: 0, stops: [
  { stopId: "StopPoint:OCETrain TER-87000002", arrTime: at(545), arrDelay: 300, depTime: null, depDelay: null, rel: 0 }] }] };
const now = at(500);
const out = { today: plan.liveRun(feed, "10", "87000002", at(540), now)?.k ?? null,
  tomorrow: plan.liveRun(feed, "10", "87000002", at(540 + 1440), now),
  other: plan.liveRun(feed, "11", "87000002", at(540), now) };""",
        tmp_path,
    )
    assert out == {"today": 0, "tomorrow": None, "other": None}


import pytest  # noqa: E402


@pytest.mark.parametrize("script", ["ui.mjs", "models.mjs", "trainpage.mjs", "dom.mjs"])
def test_every_class_used_by_the_page_script_is_styled(script):
    """Guards against losing CSS rules when editing a page (it happened once)."""
    import re

    ui = (ROOT / "site" / "app" / script).read_text(encoding="utf-8")
    css = (ROOT / "site" / "app" / "style.css").read_text(encoding="utf-8")
    used = set()
    for attr in re.findall(r'class: "([^"$]+)"', ui):
        used.update(attr.split())
    for attr in re.findall(r"class: `([^`]+)`", ui):  # dynamic: keep the literal words
        used.update(w for w in re.sub(r"\$\{[^}]*\}", " ", attr).split())
    missing = sorted(c for c in used if not re.search(rf"\.{re.escape(c)}\b", css))
    assert not missing, f"classes without CSS rule: {missing}"
