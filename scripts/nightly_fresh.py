"""Is the published site up to date? Used by .github/workflows/nightly-model.yml on scheduled runs.

Exit 0 (up to date: skip the run) when the last retrain already used the newest day archived on
Hugging Face and the timetable of the day after tomorrow is published; exit 1 (run) otherwise,
including on any error. GitHub often starts scheduled runs hours late, so "already ran today"
is not enough: a late run before the 03:00 upload would block the day's real update.
Standard library only (runs before the project is installed).
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


def up_to_date(newest_archived: str | None, newest_used: str | None, timetable_ready: bool) -> bool:
    return (
        bool(newest_archived and newest_used) and newest_used >= newest_archived and timetable_ready
    )


def newest_archived_day(repo: str) -> str | None:
    url = f"https://huggingface.co/api/datasets/{repo}/tree/main/reduced"
    with urllib.request.urlopen(url, timeout=30) as res:
        entries = json.load(res)
    days = sorted(e["path"].rsplit("=", 1)[-1] for e in entries if e.get("type") == "directory")
    return days[-1] if days else None


def main(site: Path = Path("site")) -> int:
    try:
        archived = newest_archived_day(os.environ["HF_REPO"])
        used = json.loads((site / "model" / "archive.json").read_text(encoding="utf-8"))[
            "newest_day"
        ]
    except Exception as e:  # noqa: BLE001 - any doubt means: run
        print(f"freshness unknown ({e}): run")
        return 1
    far = datetime.now(ZoneInfo("Europe/Paris")).date() + timedelta(days=2)
    ready = (site / "geo" / f"timetable-{far:%Y%m%d}.json").exists()
    fresh = up_to_date(archived, used, ready)
    print(
        f"newest archived day {archived}, used by the last retrain {used}, "
        f"timetable {far} {'published' if ready else 'missing'}: {'skip' if fresh else 'run'}"
    )
    return 0 if fresh else 1


if __name__ == "__main__":
    sys.exit(main())
