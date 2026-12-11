"""Train punctuality per station (tc.learn.punctuality) and its reading in the browser."""

# ruff: noqa: E501  (small fixtures and JavaScript snippets read better unwrapped)

import json
from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest
from test_demo_model import ROOT, needs_node, run_node

from tc.learn import punctuality as pu

PUNCT = (ROOT / "site" / "app" / "punctuality.mjs").as_uri()
D0 = date(2026, 11, 20)
TRIP = "OCESN{train}F1187_F:TER:FR:Line::{line}::87000001:87000009:5:1000:20261231"


def table(rows):
    """rows: (days back, train, line, uic, label) -> learning-table-like frame."""
    return pl.DataFrame(
        [
            {"service_date": D0 + timedelta(days=27 - back), "train": t, "brand": "TER", "line": line,
             "uic": uic, "label": label, "category": "Train TER", "is_first": False, "is_added": False}
            for back, t, line, uic, label in rows
        ],
        schema_overrides={"label": pl.Int8},
    )  # fmt: skip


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
  sentence: P.punctSentence(known, "Gare B"), fallback: P.punctSentence(unknown, "Gare B"), small: P.pctText(0.003) };""",
        {"meta": str(model / "punctuality.json"), "shard": str(model / "punctuality" / f"{100 % pu.SHARDS}.json")},
        tmp_path,
    )  # fmt: skip
    assert out["known"]["n"] == 28 and out["known"]["from"] == "train"
    assert out["known"]["p"] == pytest.approx(list(want), abs=0.001)
    assert out["unknown"]["from"] == "category" and out["unknown"]["n"] == 0 and out["none"] is None
    s = want
    assert (
        out["line"]
        == f"à l'heure {round(100 * s[0])} % · 15 min+ {round(100 * (s[2] + s[3] + s[4] + s[5]))} %"
    )
    assert out["sentence"].startswith("Ces 4 dernières semaines, à Gare B : à l'heure")
    assert "d'après ses 28 derniers passages observés" in out["sentence"]
    assert "moyenne des trains de la même catégorie" in out["fallback"]
    assert out["small"] == "< 1 %"
