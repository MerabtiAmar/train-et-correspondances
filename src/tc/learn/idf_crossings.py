"""Travel times between the SNCF stations of Île-de-France through the IDFM rail network
(metro, RER, Transilien, tram), hour by hour, from the IDFM static GTFS (nightly job).

Writes site/geo/idf-YYYYMMDD.json, read by site/app/plan.mjs as station changes whose duration
depends on the hour: {"date", "source", "licence", "stations": [uic, ...],
"links": [[from index, to index, mode, [24 x minutes or null]], ...]}. A value is the worst case
over departures every 10 min within that hour (service-day hours, 24:xx stored as hour 0):
walk from the SNCF station to a platform, wait, ride (changes included), walk to the other SNCF
station. null: no service, or longer than 90 min, at some point of that hour.

Data: "Horaires prévus sur les lignes de transport en commun d'Ile-de-France (GTFS Datahub)",
Île-de-France Mobilités, Licence Mobilités; the derived table is published under the same licence.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from datetime import date, datetime
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as csv

DEFAULT_URL = (
    "https://data.iledefrance-mobilites.fr/explore/dataset/offre-horaires-tc-gtfs-idfm/"
    "files/a925e164271e4bca93433756d6a340d1/download/"
)
SOURCE = "https://prim.iledefrance-mobilites.fr/fr/jeux-de-donnees/offre-horaires-tc-gtfs-idfm"
LICENCE = "https://cloud.fabmob.io/s/eYWWJBdM3fQiFNm"  # Licence Mobilités, as linked by IDFM
RAIL_TYPES = {"0", "1", "2", "7"}  # tram, metro, rail (RER, Transilien), funicular
IDF_BOX = (48.1, 49.25, 1.4, 3.6)  # lat min, lat max, lon min, lon max
ACCESS_KM = 0.4  # platforms this close to an SNCF station serve it
MIN_CHANGE = 120  # s between two trips at the same platform
STEP = 600  # s between sampled departures
FIRST, LAST = 4 * 3600, 25 * 3600  # sampled departures, seconds of the service day
MAX_TRAVEL = 90 * 60  # s; longer crossings are not offered
REFERENCE = 11 * 3600  # departure used to name the lines taken
INF = 2**30
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def access_seconds(km: float) -> int:
    """Walk between an SNCF station and a platform: 5 min + 15 min/km (corridors, stairs)."""
    return round((5 + 15 * km) * 60)


def line_label(route_type: str, name: str) -> str:
    if route_type == "1":
        return f"métro {name}"
    if route_type == "2":
        return f"RER {name}" if name in {"A", "B", "C", "D", "E"} else f"Transilien {name}"
    if route_type == "7":
        return "funiculaire"
    return f"tram {name}" if name.startswith("T") else name  # CDG VAL, ORLYVAL


def mode_text(labels: tuple[str, ...]) -> str:
    """'en métro 4 puis RER B'; 'à pied' when no line is taken."""
    lines = [x for i, x in enumerate(labels) if i == 0 or labels[i - 1] != x]
    return "en " + " puis ".join(lines) if lines else "à pied"


def _read(z: ZipFile, name: str, cols: list[str]) -> list[dict]:
    with z.open(name) as f:
        opts = csv.ConvertOptions(include_columns=cols, column_types={c: pa.string() for c in cols})
        return csv.read_csv(f, convert_options=opts).to_pylist()


def _seconds(hms: str | None) -> int | None:
    if not hms:
        return None
    h, m, s = hms.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def active_services(z: ZipFile, day: date) -> set[str]:
    ymd = day.strftime("%Y%m%d")
    wd = WEEKDAYS[day.weekday()]
    active = {
        c["service_id"]
        for c in _read(z, "calendar.txt", ["service_id", wd, "start_date", "end_date"])
        if c[wd] == "1" and c["start_date"] <= ymd <= c["end_date"]
    }
    for c in _read(z, "calendar_dates.txt", ["service_id", "date", "exception_type"]):
        if c["date"] == ymd:
            (active.add if c["exception_type"] == "1" else active.discard)(c["service_id"])
    return active


class Network:
    """One service day of the IDFM rail network as connections sorted by departure."""

    def __init__(self, gtfs: Path, day: date):
        z = ZipFile(gtfs)
        labels = {
            r["route_id"]: line_label(r["route_type"], r["route_short_name"] or "")
            for r in _read(z, "routes.txt", ["route_id", "route_short_name", "route_type"])
            if r["route_type"] in RAIL_TYPES and r["route_short_name"] != "TER"
        }
        services = active_services(z, day)
        trip_index: dict[str, int] = {}
        self.trip_label: list[str] = []
        for t in _read(z, "trips.txt", ["trip_id", "route_id", "service_id"]):
            if t["route_id"] in labels and t["service_id"] in services:
                trip_index[t["trip_id"]] = len(self.trip_label)
                self.trip_label.append(labels[t["route_id"]])

        cols = ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"]
        cols += ["pickup_type", "drop_off_type"]
        keys = pa.array(list(trip_index), pa.string())
        with z.open("stop_times.txt") as f:
            reader = csv.open_csv(
                f,
                read_options=csv.ReadOptions(block_size=32 << 20),
                convert_options=csv.ConvertOptions(
                    include_columns=cols, column_types={c: pa.string() for c in cols}
                ),
            )
            parts = [b.filter(pc.is_in(b.column("trip_id"), value_set=keys)) for b in reader]
        st = pa.Table.from_batches(parts, schema=parts[0].schema if parts else None).to_pydict()

        stop_index: dict[str, int] = {}
        rows = []
        for tid, a, d, sid, seq, pu, do in zip(*(st[c] for c in cols), strict=True):
            arr, dep = _seconds(a), _seconds(d)
            if arr is None and dep is None:
                continue
            k = stop_index.setdefault(sid, len(stop_index))
            rows.append((trip_index[tid], int(seq), arr if arr is not None else dep,
                         dep if dep is not None else arr, k, pu != "1", do != "1"))  # fmt: skip
        rows.sort()
        conns = [
            (a[3], b[2], a[4], b[4], a[0], a[5], b[6])  # dep, arr, from, to, trip, pickup, drop
            for a, b in zip(rows, rows[1:], strict=False)
            if a[0] == b[0]
        ]
        conns.sort(key=lambda c: (c[0], c[1]))
        self.dep, self.arr, self.u, self.v, self.trip, self.pick, self.drop = (
            [c[i] for c in conns] for i in range(7)
        )
        self.n_stops = len(stop_index)
        self.n_trips = len(self.trip_label)

        self.lat = np.full(self.n_stops, np.nan)
        self.lon = np.full(self.n_stops, np.nan)
        for s in _read(z, "stops.txt", ["stop_id", "stop_lat", "stop_lon"]):
            k = stop_index.get(s["stop_id"])
            if k is not None:
                self.lat[k], self.lon[k] = float(s["stop_lat"]), float(s["stop_lon"])

        foot: dict[tuple[int, int], int] = {}
        tr = ["from_stop_id", "to_stop_id", "min_transfer_time"]
        for t in _read(z, "transfers.txt", tr):
            a, b = stop_index.get(t["from_stop_id"]), stop_index.get(t["to_stop_id"])
            if a is None or b is None or a == b:
                continue
            sec = int(t["min_transfer_time"] or MIN_CHANGE)
            foot[a, b] = min(sec, foot.get((a, b), INF))
        self.foot: list[list[tuple[int, int]]] = [[] for _ in range(self.n_stops)]
        for (a, b), sec in foot.items():
            self.foot[a].append((b, sec))

    def access(self, lat: float, lon: float) -> list[tuple[int, int]]:
        """Platforms within ACCESS_KM of a point, with the walking time to each (s)."""
        k = math.cos(math.radians(lat))
        km = 111.2 * np.sqrt((self.lat - lat) ** 2 + ((self.lon - lon) * k) ** 2)
        near = np.flatnonzero(km <= ACCESS_KM)
        return [(int(q), access_seconds(float(km[q]))) for q in near]

    def earliest(self, sources: list[list[tuple[int, int]]], samples: np.ndarray) -> np.ndarray:
        """Connection scan for every (source, departure sample) at once.
        Returns the earliest time at each platform, shape (stops, sources * samples)."""
        n_samples = len(samples)
        width = len(sources) * n_samples
        at = np.full((self.n_stops, width), INF, np.int64)
        reach = np.full((self.n_stops, width), INF, np.int64)  # ready to board
        for s, points in enumerate(sources):
            cols = slice(s * n_samples, (s + 1) * n_samples)
            for q, walk in points:
                np.minimum(at[q, cols], samples + walk, out=at[q, cols])
                np.minimum(reach[q, cols], samples + walk, out=reach[q, cols])
        boarded = np.zeros((self.n_trips, width), bool)
        end = int(samples.max()) + MAX_TRAVEL
        start = int(np.searchsorted(self.dep, int(samples.min())))
        dep, arr, u, v = self.dep, self.arr, self.u, self.v
        trip, pick, drop = self.trip, self.pick, self.drop
        for i in range(start, len(dep)):
            if dep[i] > end:
                break
            b = boarded[trip[i]]
            if pick[i]:
                np.logical_or(b, reach[u[i]] <= dep[i], out=b)
            if not drop[i] or not b.any():
                continue
            cand = np.where(b, arr[i], INF)
            better = cand < at[v[i]]
            if not better.any():
                continue
            np.minimum(at[v[i]], cand, out=at[v[i]])
            np.minimum(reach[v[i]], cand + MIN_CHANGE, out=reach[v[i]])
            for w, sec in self.foot[v[i]]:
                np.minimum(at[w], cand + sec, out=at[w])
                np.minimum(reach[w], cand + sec, out=reach[w])
        return at

    def lines_taken(
        self, source: list[tuple[int, int]], t0: int
    ) -> tuple[list[int], list[tuple[str, ...]]]:
        """Earliest time at each platform leaving at t0 and the lines used (scalar scan, to name
        the lines of a crossing)."""
        at = [INF] * self.n_stops
        reach = [INF] * self.n_stops
        via: list[tuple[str, ...]] = [()] * self.n_stops
        for q, walk in source:
            at[q] = reach[q] = min(at[q], t0 + walk)
        on: dict[int, tuple[str, ...]] = {}
        start = int(np.searchsorted(self.dep, t0))
        for i in range(start, len(self.dep)):
            if self.dep[i] > t0 + MAX_TRAVEL:
                break
            t = self.trip[i]
            if t not in on and self.pick[i] and reach[self.u[i]] <= self.dep[i]:
                on[t] = via[self.u[i]] + (self.trip_label[t],)
            if t not in on or not self.drop[i] or self.arr[i] >= at[self.v[i]]:
                continue
            a, x = self.arr[i], self.v[i]
            at[x], reach[x], via[x] = a, min(reach[x], a + MIN_CHANGE), on[t]
            for w, sec in self.foot[x]:
                if a + sec < at[w]:
                    at[w], reach[w], via[w] = a + sec, a + sec, on[t]
        return at, via


def crossings(
    net: Network, stations: dict[str, list], day: date, reference: int = REFERENCE
) -> dict:
    """Hourly crossing times between the SNCF stations of Île-de-France."""
    lat0, lat1, lon0, lon1 = IDF_BOX
    access = {}
    for uic, (_, lat, lon) in sorted(stations.items()):
        if lat is None or lon is None or not (lat0 <= lat <= lat1 and lon0 <= lon <= lon1):
            continue
        points = net.access(lat, lon)
        if points:
            access[uic] = points
    uics = list(access)
    samples = np.arange(FIRST, LAST, STEP, dtype=np.int64)
    hours = (samples // 3600) % 24
    at = net.earliest([access[u] for u in uics], samples) if uics else None
    links = []
    for s, a in enumerate(uics):
        cols = slice(s * len(samples), (s + 1) * len(samples))
        ref_at, ref_via = net.lines_taken(access[a], reference)
        for t, b in enumerate(uics):
            if s == t:
                continue
            arrival = np.min([at[q, cols] + walk for q, walk in access[b]], axis=0)
            travel = arrival - samples
            per_hour: list[int | None] = [None] * 24
            for h in range(24):
                vals = travel[hours == h]
                if len(vals) and vals.max() <= MAX_TRAVEL:
                    per_hour[h] = math.ceil(int(vals.max()) / 60)
            if all(x is None for x in per_hour):
                continue
            q_ref = min(access[b], key=lambda qw: ref_at[qw[0]] + qw[1])[0]
            mode = mode_text(ref_via[q_ref]) if ref_at[q_ref] < INF else "en transports en commun"
            links.append([s, t, mode, per_hour])
    return {
        "date": day.strftime("%Y%m%d"),
        "source": SOURCE,
        "licence": LICENCE,
        "attribution": "Contient des informations des horaires prévus Île-de-France Mobilités, "
        "mises à disposition aux conditions de la « Licence Mobilités »",
        "stations": uics,
        "links": links,
    }


def download(url: str, dest: Path) -> Path:
    import httpx

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=300) as r:
        r.raise_for_status()
        with tmp.open("wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
    tmp.replace(dest)
    return dest


def write_all(gtfs: Path, site: Path, days: list[date]) -> dict[str, int]:
    """idf-YYYYMMDD.json for each day; removes files of other days."""
    geo = site / "geo"
    stations = json.loads((geo / "stations.json").read_text(encoding="utf-8"))
    keep = {f"idf-{d:%Y%m%d}.json" for d in days}
    for old in geo.glob("idf-*.json"):
        if old.name not in keep:
            old.unlink()
    sizes = {}
    for d in days:
        out = crossings(Network(gtfs, d), stations, d)
        path = geo / f"idf-{d:%Y%m%d}.json"
        text = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
        path.write_text(text, encoding="utf-8")
        sizes[path.name] = len(out["links"])
    return sizes


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--site", type=Path, default=Path("site"))
    ap.add_argument("--gtfs", type=Path, required=True, help="IDFM GTFS zip (downloaded if absent)")
    ap.add_argument("--download", action="store_true", help="download the zip first")
    ap.add_argument("--days", nargs="*", help="YYYYMMDD; default: days of geo/timetable-*.json")
    args = ap.parse_args()
    if args.download:
        download(os.environ.get("IDFM_GTFS_URL") or DEFAULT_URL, args.gtfs)
    if args.days:
        days = [datetime.strptime(x, "%Y%m%d").date() for x in args.days]
    else:
        days = sorted(
            datetime.strptime(p.stem.removeprefix("timetable-"), "%Y%m%d").date()
            for p in (args.site / "geo").glob("timetable-*.json")
        )
    print(json.dumps(write_all(args.gtfs, args.site, days)))


if __name__ == "__main__":
    main()
