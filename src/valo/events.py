"""Read the list of events to load (config/events.csv)."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from valo.scrape.vlr import event_id_from_url

REGIONS = {"americas", "emea", "pacific", "china"}


@dataclass
class EventSpec:
    event_id: int
    url: str
    region: str | None
    tier: int
    note: str


def read_events(path: Path, include_skipped: bool = False) -> list[EventSpec]:
    lines = [ln for ln in Path(path).read_text(encoding="utf-8").splitlines()
             if ln.strip() and not ln.lstrip().startswith("#")]
    out = []
    for i, row in enumerate(csv.DictReader(lines), start=2):
        region = (row.get("region") or "").strip().lower() or None
        if region is not None and region not in REGIONS:
            raise ValueError(f"{path} row {i}: unknown region {region!r}")
        if not include_skipped and (row.get("include") or "1").strip() == "0":
            continue
        url = row["url"].strip()
        out.append(EventSpec(event_id_from_url(url), url, region,
                             int((row.get("tier") or "1").strip()), (row.get("note") or "").strip()))
    return out
