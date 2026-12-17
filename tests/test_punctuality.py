"""Train punctuality per station (tc.learn.punctuality) and its reading in the browser."""

# ruff: noqa: E501  (small fixtures and JavaScript snippets read better unwrapped)

import json
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

import numpy as np
import polars as pl
import pytest
from test_demo_model import ROOT, needs_node, run_node

from tc.learn import punctuality as pu

PUNCT = (ROOT / "site" / "app" / "punctuality.mjs").as_uri()
D0 = date(2026, 11, 20)
TRIP = "OCESN{train}F1187_F:TER:FR:Line::{line}::87000001:87000009:5:1000:20261231"


DELAY = {0: 1.0, 1: 7.0, 2: 20.0, 3: 40.0, 4: 70.0, 5: None}  # minutes late for each class


def table(rows):
    """rows: (days back, train, line, uic, label) -> learning-table-like frame; stations are
    served in the order of their codes, 10 min apart."""
    out = []
    for back, t, line, uic, label in rows:
        day = D0 + timedelta(days=27 - back)
        out.append(
            {
                "service_date": day,
                "start_date": day.strftime("%Y%m%d"),
                "trip_id": f"T{t}",
                "train": t,
                "brand": "TER",
                "line": line,
                "uic": uic,
                "label": label,
                "delay_min": DELAY[label],
                "planned": datetime.combine(day, datetime.min.time())
                + timedelta(minutes=10 * int(uic[-2:])),
                "category": "Train TER",
                "is_first": False,
                "is_added": False,
            }
        )
    return pl.DataFrame(out, schema_overrides={"label": pl.Int8})  # fmt: skip


def history_rows():
    rows = []
    for back in range(28):
        rows += [(back, "100", "L1", "87000002", 2 if back % 2 else 0)]  # late 15-30 one day in 2
        rows += [(back, "200", "L1", "87000002", 0), (back, "300", "L1", "87000003", 0)]
        rows += [(back, "400", "L2", "87000002", 5 if back % 10 == 0 else 0)]
    return rows


def test_shrinkage_goes_through_the_line_at_the_station():
    fitted = pu.fit(pu.history(table(history_rows())))
    targets = pl.DataFrame({
        "brand": ["TER"] * 4, "line": ["L1", "L1", "L1", "L9"],
        "uic": ["87000002", "87000002", "87000003", "87000002"], "train": ["100", "200", "999", "999"],
    })  # fmt: skip
    p = pu.predict(fitted, targets)
    assert np.allclose(p.sum(axis=1), 1)
    late_100, late_200, new_l1, new_l9 = p[:, 2]
    assert late_100 > 0.3  # its own history: late one day in two
    assert late_200 < late_100 and late_200 > 0.01  # on time, pulled a little towards the line
    assert new_l1 < late_200  # unseen train: same line at another (punctual) station
    assert p[3, 5] > p[0, 5]  # unknown line: the brand, where train 400 is sometimes cancelled


def test_held_out_scores_the_last_days_on_earlier_ones():
    out = pu.held_out(pu.history(table(history_rows())))
    assert out["days"] == [(D0 + timedelta(days=k)).isoformat() for k in range(24, 28)]
    assert out["stops"] == 16
    assert set(out["events"]) == {"late_5", "late_15", "cancelled"}
    assert 0 <= out["events"]["late_15"]["ece"] <= 1


def write_static(folder, day):
    folder.mkdir(parents=True)
    trips = {
        "T1": TRIP.format(train="100", line="L1"), "T2": TRIP.format(train="999", line="L1"),
        "T3": "OCESN555F1187_F:TER:FR:Line::L1::87000001:87000009:5:1000:20261231",
    }  # fmt: skip
    pl.DataFrame(
        {"service_id": ["S"], "date": [day.strftime("%Y%m%d")], "exception_type": [1]}
    ).write_parquet(folder / "calendar_dates.parquet")
    pl.DataFrame({"trip_id": list(trips.values()), "service_id": ["S"] * 3}).write_parquet(
        folder / "trips.parquet"
    )
    stops = []
    for key, trip in trips.items():
        cat = "Car TER" if key == "T3" else "Train TER"
        for seq, uic in enumerate(["87000001", "87000002", "87000003"], 1):
            stops.append(
                {"trip_id": trip, "stop_id": f"StopPoint:OCE{cat}-{uic}", "stop_sequence": seq}
            )
    pl.DataFrame(stops).write_parquet(folder / "stop_times.parquet")


@needs_node
def test_files_written_for_the_site_and_read_by_the_browser(tmp_path):
    day = D0 + timedelta(days=28)
    static = tmp_path / "static"
    write_static(static, day)
    t = table(history_rows())
    sizes = pu.write(t, static, [day], tmp_path / "site")
    model = tmp_path / "site" / "model"
    meta = json.loads((model / "punctuality.json").read_text(encoding="utf-8"))
    assert meta["shards"] == pu.SHARDS and meta["classes"][-1] == "cancelled"
    assert set(meta["by_category"]) == {"Train TER"} and meta["held_out"]["stops"] == 16
    shard = json.loads(
        (model / "punctuality" / f"{100 % pu.SHARDS}.json").read_text(encoding="utf-8")
    )
    assert set(shard["100"]) == {"87000002", "87000003"}  # the origin is left out
    assert shard["100"]["87000002"][0] == 28  # passages observed
    assert "555" not in json.dumps(sorted(sizes))  # coaches are not in the timetables either
    assert all(len(v) == 6 for v in shard["100"].values())
    assert meta["recent"] == {"first": D0.isoformat(), "days": 28}
    recent = json.loads((model / "recent" / f"{100 % pu.SHARDS}.json").read_text(encoding="utf-8"))
    assert recent["100"][:2] == [20, 1] and len(recent["100"]) == 28  # late 15-30 one day in 2
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = {e.text for e in ET.parse(tmp_path / "site" / "sitemap.xml").findall("s:url/s:loc", ns)}
    assert {f"{pu.SITE_URL}/train?n={t}" for t in ("100", "200", "400", "999")} <= locs
    assert not any(loc.endswith("=555") for loc in locs)  # coaches have no page

    targets = pl.DataFrame(
        {"brand": ["TER"], "line": ["L1"], "uic": ["87000002"], "train": ["100"]}
    )
    want = pu.predict(pu.fit(pu.history(t)), targets)[0]
    out = run_node(
        f'import * as P from "{PUNCT}";\n'
        """const meta = JSON.parse(readFileSync(input.meta, "utf8"));
const shards = { [P.shardOf(meta, "100")]: JSON.parse(readFileSync(input.shard, "utf8")) };
const known = P.lookup(meta, shards, "100", "87000002", "Train TER");
const unknown = P.lookup(meta, shards, "424242", "87000002", "Train TER");
const out = { known, unknown, none: P.lookup(meta, shards, "424242", "87000002", "Bus"), line: P.punctLine(known),
  sentence: P.punctSentence(known, "Gare B"), basis: P.punctBasis(known), fallback: P.punctBasis(unknown),
  tenths: P.tenths(known), shares: P.shares(known),
  freq: [0.97, 0.68, 0.12, 0.04, 0.015, 0.002].map(P.freq), oneIn: [0.043, 0.015, 0.3].map(P.oneIn),
  plural: P.punctSentence({ p: [0.6, 0.2, 0.2, 0, 0, 0], n: 20, from: "train" }, "X") };""",
        {"meta": str(model / "punctuality.json"), "shard": str(model / "punctuality" / f"{100 % pu.SHARDS}.json")},
        tmp_path,
    )  # fmt: skip
    assert out["known"]["n"] == 28 and out["known"]["from"] == "train"
    assert out["known"]["p"] == pytest.approx(list(want), abs=0.001)
    assert out["unknown"]["from"] == "category" and out["unknown"]["n"] == 0 and out["none"] is None
    s = want
    sh = out["shares"]  # the traveller's classes: < 5 min, 5-14, 15 or more, cancelled
    assert sh["ok"] == pytest.approx(s[0], abs=0.001) and sh["late"] == pytest.approx(
        s[1], abs=0.001
    )
    assert sh["bad"] == pytest.approx(s[2] + s[3] + s[4], abs=0.002)
    assert sh["x"] == pytest.approx(s[5], abs=0.001)
    t = out["tenths"]  # one dot per train out of 10, largest remainders
    assert sum(t.values()) == 10 and all(abs(t[k] - 10 * sh[k]) < 1 for k in t)
    assert out["line"].startswith("à l'heure ")
    assert out["sentence"].startswith(f"Sur 10 arrivées à Gare B : {t['ok']} à l'heure")
    assert out["basis"] == "D'après ses 28 derniers passages, ces 4 dernières semaines."
    assert out["fallback"].startswith("Pas encore d'historique pour ce train")
    assert out["freq"] == [
        "presque toujours",
        "7 fois sur 10",
        "1 fois sur 10",
        "rarement (1 fois sur 25)",
        "rarement (1 fois sur 75)",
        "très rarement",
    ]
    assert out["oneIn"][:2] == [25, 75]
    assert out["plural"] == "Sur 10 arrivées à X : 6 à l'heure, 2 petits retards, 2 gros retards."


def test_recent_tells_how_each_train_ended_each_day():
    rows = []
    for back in range(4):  # 11 other trains every day: day 4 back, with one run, is partial
        rows += [(back, "200", "L1", "87000002", 0), (back, "200", "L1", "87000003", 0)]
        rows += [(back, str(500 + k), "L1", "87000003", 0) for k in range(10)]
    rows += [(3, "100", "L1", "87000002", 0), (3, "100", "L1", "87000003", 1)]  # +7 min at the end
    rows += [(2, "100", "L1", "87000002", 5), (2, "100", "L1", "87000003", 5)]  # cancelled
    rows += [(1, "100", "L1", "87000002", 0), (1, "100", "L1", "87000003", 5)]  # stopped short
    rows += [(4, "300", "L1", "87000003", 0)]
    twice = table([(3, "100", "L1", "87000004", 4)]).with_columns(pl.lit("T100b").alias("trip_id"))
    days, runs = pu.recent(pl.concat([table(rows), twice]))
    assert days == [D0 + timedelta(days=k) for k in range(24, 28)]
    assert runs["100"] == [7, -1, -2, None]  # the run with most stops wins; not seen on day 4
    assert runs["200"] == [1, 1, 1, 1] and "300" not in runs


def test_history_follows_line_ids_renewed_with_the_timetable():
    hist = pu.history(table([
        (0, "100", "OLD", "87000002", 0), (0, "200", "OLD", "87000002", 0), (0, "300", "KEEP", "87000002", 0),
    ]))  # fmt: skip
    tg = pl.DataFrame({
        "train": ["100", "300", "400"], "uic": ["87000002"] * 3, "brand": ["TER"] * 3,
        "line": ["NEW", "KEEP", "NEW2"], "category": ["Train TER"] * 3,
    })  # fmt: skip
    aligned = pu.align_lines(hist, tg).sort("train")
    assert aligned["line"].to_list() == ["NEW", "NEW", "KEEP"]  # 200: its line moved with 100
    assert aligned.columns == hist.columns and aligned.height == hist.height


def test_sitemap_lists_one_page_per_train():
    xml = pu.sitemap(["100", "6611"], base="https://example.org")
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = [e.text for e in ET.fromstring(xml).findall("s:url/s:loc", ns)]
    assert locs == ["https://example.org/", "https://example.org/modeles",
                    "https://example.org/train?n=100", "https://example.org/train?n=6611"]  # fmt: skip
