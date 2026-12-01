"""Île-de-France crossing times from a tiny synthetic IDFM GTFS."""

import json
from datetime import date
from zipfile import ZipFile

from tc.learn import idf_crossings as idf

DAY = date(2026, 12, 2)  # a Wednesday


def hm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}:00"


def make_gtfs(path, both_ways=False):
    """Metro 1: P1 -> P2 every 10 min 06:00-08:50 (10 min ride); 3-min walk P2 -> P3;
    RER B: P3 -> P4 every 10 min 06:05-08:55 (10 min ride). A TER (excluded) and a metro trip
    of a service removed that day (calendar_dates) would both make the crossing shorter."""
    trips = ["route_id,service_id,trip_id"]
    times = ["trip_id,arrival_time,departure_time,stop_id,stop_sequence,pickup_type,drop_off_type"]

    def trip(tid, route, service, stops):
        trips.append(f"{route},{service},{tid}")
        for seq, (stop, minute) in enumerate(stops):
            times.append(f"{tid},{hm(minute)},{hm(minute)},{stop},{seq},0,0")

    for k in range(18):
        trip(f"m{k}", "M1", "S1", [("P1", 360 + 10 * k), ("P2", 370 + 10 * k)])
        trip(f"r{k}", "RB", "S1", [("P3", 365 + 10 * k), ("P4", 375 + 10 * k)])
    if both_ways:  # metro P2 -> P1 06:00-08:50, RER P4 -> P3 06:00-08:50
        for k in range(18):
            trip(f"mb{k}", "M1", "S1", [("P2", 360 + 10 * k), ("P1", 370 + 10 * k)])
            trip(f"rb{k}", "RB", "S1", [("P4", 360 + 10 * k), ("P3", 370 + 10 * k)])
    trip("ter", "TER1", "S1", [("P1", 360), ("P4", 365)])
    trip("gone", "M1", "S2", [("P1", 330), ("P2", 340)])
    files = {
        "routes.txt": "route_id,route_short_name,route_type\n"
        "M1,1,1\nRB,B,2\nTER1,TER,2\nBUS,42,3\n",
        "calendar.txt": "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,"
        "start_date,end_date\n"
        "S1,1,1,1,1,1,1,1,20260101,20271231\nS2,1,1,1,1,1,1,1,20260101,20271231\n",
        "calendar_dates.txt": "service_id,date,exception_type\nS2,20261202,2\n",
        "trips.txt": "\n".join(trips) + "\n",
        "stop_times.txt": "\n".join(times) + "\n",
        "stops.txt": "stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station\n"
        "A1,Gare A métro,48.8000,2.3000,1,\nA23,Châtelet,48.8502,2.3500,1,\n"
        "A4,Gare B RER,48.9000,2.4000,1,\nP1,Gare A métro,48.8000,2.3000,0,A1\n"
        "P2,Châtelet,48.8500,2.3500,0,A23\nP3,Châtelet,48.8505,2.3500,0,A23\n"
        "P4,Gare B RER,48.9000,2.4000,0,A4\n",
        "transfers.txt": "from_stop_id,to_stop_id,transfer_type,min_transfer_time\nP2,P3,2,180\n",
    }
    with ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return path


STATIONS = {
    "87000001": ["Gare A", 48.8000, 2.3000],  # on P1: 5 min walk to the platform
    "87000002": ["Gare B", 48.9000, 2.4000],  # on P4
    "87000003": ["Gare sans métro", 48.6000, 2.6000],  # no platform within 400 m
    "87000004": ["Lyon Part Dieu", 45.760, 4.859],  # outside Île-de-France
}


def test_hourly_worst_case_crossing_with_change_and_walks(tmp_path):
    net = idf.Network(make_gtfs(tmp_path / "idfm.zip"), DAY)
    out = idf.crossings(net, STATIONS, DAY, reference=6 * 3600)
    assert out["stations"] == ["87000001", "87000002"]
    assert out["licence"] and "Licence Mobilités" in out["attribution"]
    [[i, j, mode, hours]] = out["links"]  # nothing runs from B to A
    assert (i, j, mode) == (0, 1, "en métro 1 puis RER B")
    # leave A at 06:00: walk 5, metro 06:10-06:20, walk 3, RER 06:25-06:35, walk 5 -> 40 min;
    # 05:00 waits for the first metro (90 min); 04:50 or 08:40 cannot make it within 90 min
    assert hours[5] == 90 and hours[6] == 40 and hours[7] == 40
    assert hours[4] is None and hours[8] is None and hours[12] is None


def test_labels_and_modes():
    assert idf.line_label("1", "14") == "métro 14"
    assert idf.line_label("2", "D") == "RER D"
    assert idf.line_label("2", "P") == "Transilien P"
    assert idf.line_label("0", "T4") == "tram T4"
    assert idf.line_label("0", "CDG VAL") == "CDG VAL"
    assert idf.mode_text(("métro 4", "métro 4", "RER B")) == "en métro 4 puis RER B"
    assert idf.mode_text(()) == "à pied"
    labels = ["métro 14", "tram T2", "métro 4", "RER E", "Transilien L", "métro 11", "RER A"]
    assert sorted(labels, key=idf.line_key) == [
        "RER A", "RER E", "Transilien L", "métro 4", "métro 11", "métro 14", "tram T2"
    ]  # fmt: skip


def test_write_all_keeps_only_requested_days(tmp_path):
    gtfs = make_gtfs(tmp_path / "idfm.zip")
    geo = tmp_path / "site" / "geo"
    geo.mkdir(parents=True)
    (geo / "stations.json").write_text(json.dumps(STATIONS), encoding="utf-8")
    (geo / "idf-20261101.json").write_text("{}", encoding="utf-8")
    (geo / "idf-access-20261101.json").write_text("{}", encoding="utf-8")
    sizes = idf.write_all(gtfs, tmp_path / "site", [DAY])
    # metro A -> Châtelet and RER Châtelet -> B only (one way each in this network)
    assert sizes == {"idf-20261202.json": 1, "idf-stations.json": 1, "idf-access-20261202.json": 2}
    assert sorted(p.name for p in geo.glob("idf-*.json")) == [
        "idf-20261202.json",
        "idf-access-20261202.json",
        "idf-stations.json",
    ]
    areas = json.loads((geo / "idf-stations.json").read_text(encoding="utf-8"))["areas"]
    assert areas == [
        ["A23", "Châtelet", 48.8502, 2.35, "RER B · métro 1", 36]
    ]  # 18 metro + 18 RER calls


def hours_of(text: str) -> dict[int, int]:
    return {h: ord(c) - 35 for h, c in enumerate(text) if c != "!"}


def test_access_between_ile_de_france_stations_and_sncf_hubs(tmp_path):
    net = idf.Network(make_gtfs(tmp_path / "idfm.zip", both_ways=True), DAY)
    access = idf.hub_access(net, STATIONS)
    uics = list(access)
    at = net.earliest([access[u] for u in uics], idf.departures())
    areas = idf.select_areas(net, STATIONS, uics)
    assert [a["id"] for a in areas] == ["A23"]  # A1 and A4 sit on the SNCF stations
    out = idf.area_access(net, areas, access, at, uics, DAY, reference=6 * 3600)
    assert out["areas"] == ["A23"] and out["hubs"] == ["87000001", "87000002"]
    frm = {(h, a): (out["modes"][m], hours_of(x)) for h, a, m, x in out["from"]}
    to = {(a, h): (out["modes"][m], hours_of(x)) for a, h, m, x in out["to"]}
    # Gare A -> Châtelet: walk 5, metro every 10 min (10 min ride), 3 min out to the street
    assert frm[0, 0] == ("en métro 1", {5: 73, 6: 23, 7: 23})
    assert frm[1, 0] == ("en RER B", {5: 73, 6: 23, 7: 23})
    # Châtelet -> Gare B: 3 min to the platform, RER, walk 5 (latest-departure scan, 5-min grid)
    assert to[0, 1] == ("en RER B", {5: 80, 6: 20, 7: 20, 8: 20})
    assert to[0, 0] == ("en métro 1", {5: 75, 6: 25, 7: 25})
