"""Calendar export (site/app/ics.mjs): iCalendar file and Google Calendar link of a journey."""

# ruff: noqa: E501  (JavaScript snippets read better unwrapped)

from test_demo_model import ROOT, needs_node, run_node

ICS = (ROOT / "site" / "app" / "ics.mjs").as_uri()
PLAN = (ROOT / "site" / "app" / "plan.mjs").as_uri()


@needs_node
def test_journey_exported_as_calendar_events(tmp_path):
    out = run_node(
        f'import * as I from "{ICS}";\nimport {{ parisMidnight }} from "{PLAN}";\n'
        """const names = { A: "Paris Gare de Lyon", B: "Lyon Part-Dieu", C: "Marseille", D: "Bourg-en-Bresse" };
const opts = { name: (u) => names[u], tag: (t) => `${t.category === "TGV INOUI" ? "TGV" : "TER"} ${t.train}`, base: "https://example.org" };
const tgv = { train: "6611", category: "TGV INOUI", day: "20261215", stops: [{ uic: "A", arr: -1, dep: 420 }, { uic: "B", arr: 540, dep: 545 }, { uic: "C", arr: 600, dep: -1 }] };
const ter = { train: "17000", category: "Train TER", day: "20261215", stops: [{ uic: "B", arr: -1, dep: 560 }, { uic: "D", arr: 620, dep: -1 }] };
const j = { legs: [{ trip: tgv, from: 0, to: 1 }, { trip: ter, from: 0, to: 1 }], connections: [{ uic: "B", gap: 15, risk: 0.12 }] };
const events = I.journeyEvents(j, parisMidnight("20261215"), opts);
const ics = I.calendar(events, Date.UTC(2026, 11, 14, 20, 0, 0) / 1000);
const long = "DESCRIPTION:" + "é".repeat(100);
const folded = I.foldLine(long);
const out = { events, ics, folded, unfolded: folded.replaceAll("\\r\\n ", ""),
  sizes: folded.split("\\r\\n").map((l) => new TextEncoder().encode(l).length),
  text: I.icsText("a,b;c\\\\d\\ne"), date: I.icsDate(Date.UTC(2026, 11, 15, 6, 0, 0) / 1000),
  summary: I.journeySummary(events, j, opts), note: I.NOTE };
out.google = I.googleLink(out.summary);""",
        {},
        tmp_path,
    )  # fmt: skip
    first, second = out["events"]
    assert out["date"] == "20261215T060000Z"
    assert first["start"] == 1797314400 and first["end"] == 1797321600  # 07:00 -> 09:00 Paris
    assert first["summary"] == "TGV 6611 Paris Gare de Lyon → Lyon Part-Dieu"
    assert first["location"] == "Gare de Paris Gare de Lyon"
    assert first["url"] == "https://example.org/train?n=6611&de=A&a=B&j=20261215"
    assert "(direction Marseille)" in first["description"]
    assert (
        "Correspondance à Lyon Part-Dieu : 15 min de marge, environ 88 chances sur 100 de l'avoir."
        in first["description"]
    )
    assert (
        first["alarmMin"] == 30
        and "alarmMin" not in second
        and "Correspondance à" not in second["description"]
    )
    assert first["uid"] == "6611-20261215-A-B@train-correspondances"

    ics = out["ics"]
    assert ics.startswith("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n") and ics.endswith(
        "END:VCALENDAR\r\n"
    )
    assert "\n" not in ics.replace("\r\n", "")  # CRLF only
    assert (
        ics.count("BEGIN:VEVENT") == 2
        and ics.count("BEGIN:VALARM") == 1
        and "TRIGGER:-PT30M" in ics
    )
    assert "DTSTART:20261215T060000Z" in ics and "DTEND:20261215T092000Z" in ics
    assert all(len(line.encode("utf-8")) <= 75 for line in ics.split("\r\n"))
    unfolded = ics.replace("\r\n ", "")
    assert "SUMMARY:TER 17000 Lyon Part-Dieu → Bourg-en-Bresse" in unfolded
    assert (
        "\\nRetards en direct et ponctualité de ce train : https://example.org/train?n=6611"
        in unfolded
    )

    assert out["unfolded"] == "DESCRIPTION:" + "é" * 100 and max(out["sizes"]) <= 75
    assert out["text"] == r"a\,b\;c\\d\ne"

    s = out["summary"]
    assert s["summary"] == "Train Paris Gare de Lyon → Bourg-en-Bresse"
    assert (s["start"], s["end"]) == (first["start"], second["end"])
    assert s["description"].count(out["note"]) == 1 and s["description"].endswith(out["note"])
    assert out["google"].startswith(
        "https://calendar.google.com/calendar/render?action=TEMPLATE&text=Train+Paris"
    )
    assert "dates=20261215T060000Z%2F20261215T092000Z" in out["google"]
