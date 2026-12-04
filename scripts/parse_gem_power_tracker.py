"""
Parse Global Energy Monitor's "Global Integrated Power Tracker" into a clean
Spain-only CSV/JSON with coordinates.

Like the ESIOS UP export, GEM's file can't be fetched by script (see that
folder's README) -- someone has to request it from
https://globalenergymonitor.org/projects/global-integrated-power-tracker/download-data/
(a name/email/organization form) and drop the downloaded .xlsx into
data/manual_input/gem_power_tracker/. The raw file is git-ignored (30+MB
global dataset, only the Spain slice is committed).

License: Global Energy Monitor data is CC BY 4.0 (attribution required on
sharing/adapting). ~29% of Spain rows (those with a "TZ ID" in
"Other IDs (unit/phase)") are instead sourced from TransitionZero's Solar
Asset Mapper under CC BY-NC 4.0 (non-commercial only) -- these are flagged
in the `cc_by_nc_subset` column rather than silently inherited as CC BY.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANUAL_DIR = ROOT / "data" / "manual_input" / "gem_power_tracker"
PROCESSED_DIR = ROOT / "data" / "processed"

COLUMNS = [
    "Type", "Plant / Project name", "Unit / Phase name",
    "Plant / Project name (local)", "Capacity (MW)", "Status",
    "Start year", "Retired year", "Technology", "Owner(s)", "Operator(s)",
    "Parent(s)", "Latitude", "Longitude", "Location accuracy", "City",
    "Local area (taluk, county)", "Major area (prefecture, district)",
    "Subnational unit (state, province)", "GEM location ID",
    "GEM unit/phase ID", "GEM.Wiki URL",
]

RENAME = {
    "Type": "technology_category",
    "Plant / Project name": "plant_name",
    "Unit / Phase name": "unit_name",
    "Plant / Project name (local)": "plant_name_local",
    "Capacity (MW)": "mw",
    "Status": "status",
    "Start year": "start_year",
    "Retired year": "retired_year",
    "Technology": "technology_detail",
    "Owner(s)": "owners",
    "Operator(s)": "operators",
    "Parent(s)": "parents",
    "Latitude": "lat",
    "Longitude": "lon",
    "Location accuracy": "location_accuracy",
    "City": "city",
    "Local area (taluk, county)": "local_area",
    "Major area (prefecture, district)": "major_area",
    "Subnational unit (state, province)": "province",
    "GEM location ID": "gem_location_id",
    "GEM unit/phase ID": "gem_unit_id",
    "GEM.Wiki URL": "gem_wiki_url",
}


def _latest_workbook() -> Path:
    files = sorted(MANUAL_DIR.glob("*.xlsx"))
    if not files:
        raise FileNotFoundError(
            f"No GEM workbook found in {MANUAL_DIR}. "
            "Request it from globalenergymonitor.org/projects/global-integrated-power-tracker/"
            "download-data/ and drop the .xlsx there."
        )
    return files[-1]


def parse(country: str = "Spain") -> list[dict]:
    import openpyxl  # local import: this module is heavy and only needed here

    source = _latest_workbook()
    wb = openpyxl.load_workbook(source, read_only=True, data_only=True)
    ws = wb["Power facilities"]

    rows_iter = ws.iter_rows(values_only=True)
    header = next(rows_iter)
    col_idx = {name: header.index(name) for name in COLUMNS}
    country_idx = header.index("Country/area")
    other_ids_idx = header.index("Other IDs (unit/phase)")

    records = []
    for row in rows_iter:
        if row[country_idx] != country:
            continue
        record = {RENAME[c]: row[col_idx[c]] for c in COLUMNS}
        other_ids = row[other_ids_idx] or ""
        record["cc_by_nc_subset"] = "TZ" in str(other_ids)
        records.append(record)

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    out_csv = PROCESSED_DIR / "gem_spain.csv"
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0].keys()))
        writer.writeheader()
        writer.writerows(records)

    # The JSON is what the map fetches in-browser -- keep it lean (compact,
    # map-relevant fields only). The CSV above keeps every field for analysis.
    map_fields = [
        "technology_category", "plant_name", "unit_name", "mw", "status",
        "technology_detail", "owners", "operators", "province", "lat", "lon",
        "location_accuracy", "gem_wiki_url", "cc_by_nc_subset",
    ]
    slim_records = [{k: r[k] for k in map_fields} for r in records]
    out_json = PROCESSED_DIR / "gem_spain.json"
    out_json.write_text(
        json.dumps(slim_records, ensure_ascii=False, separators=(",", ":"), default=str),
        encoding="utf-8",
    )

    print(f"Parsed {source.name} -> gem_spain.csv/.json ({len(records)} rows)")
    return records


if __name__ == "__main__":
    parse()
