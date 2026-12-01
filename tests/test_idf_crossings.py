"""Île-de-France crossing times from a tiny synthetic IDFM GTFS."""

import json
from datetime import date
from zipfile import ZipFile

from tc.learn import idf_crossings as idf

DAY = date(2026, 12, 2)  # a Wednesday


def hm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}:00"


def make_gtfs(path):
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
        "stops.txt": "stop_id,stop_lat,stop_lon\nP1,48.8000,2.3000\nP2,48.8500,2.3500\n"
        "P3,48.8505,2.3500\nP4,48.9000,2.4000\n",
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


def test_write_all_keeps_only_requested_days(tmp_path):
    gtfs = make_gtfs(tmp_path / "idfm.zip")
    geo = tmp_path / "site" / "geo"
    geo.mkdir(parents=True)
    (geo / "stations.json").write_text(json.dumps(STATIONS), encoding="utf-8")
    (geo / "idf-20261101.json").write_text("{}", encoding="utf-8")
    sizes = idf.write_all(gtfs, tmp_path / "site", [DAY])
    assert sizes == {"idf-20261202.json": 1}
    assert sorted(p.name for p in geo.glob("idf-*.json")) == ["idf-20261202.json"]
