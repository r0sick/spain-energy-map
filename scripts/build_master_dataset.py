"""
Join the ESIOS UP export with OMIE's agent registry into one master table:
UP code <-> technology <-> MW <-> representing Market Agent.

Requires data/processed/esios_up_export.csv and omie_agents.csv to already
exist (run parse_esios_up_export.py and fetch_omie_lists.py first).

Coordinates come from scripts/crossmatch_power_plants_up.py's fuzzy join
against the merged REE+OSM plant dataset (build_power_plants.py), if
data/processed/power_plants_up_crossmatch.csv exists (run that script
first). Match rates vary a lot by technology -- see that script's
docstring -- so most UPs will have no lat/lon at all; that's an honest
"unmatched", not a bug.

(Superseded crossmatch_osm_up.py / OSM alone, and before that
crossmatch_gem_up.py / Global Energy Monitor, as the lat/lon source --
REE's own geocoded registry plus OSM for the solar it's missing turned out
to match ESIOS's registered capacity better across the board; see README.)
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from technology_groups import to_group

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"


def build() -> pd.DataFrame:
    up = pd.read_csv(PROCESSED_DIR / "esios_up_export.csv")
    agents = pd.read_csv(PROCESSED_DIR / "omie_agents.csv")

    master = up.merge(
        agents, how="left", on="agent_code", validate="many_to_one"
    )
    master["technology_group"] = master["technology"].fillna("").apply(to_group)

    crossmatch_path = PROCESSED_DIR / "power_plants_up_crossmatch.csv"
    if crossmatch_path.exists():
        crossmatch = pd.read_csv(crossmatch_path)[["up_code", "lat", "lon", "match_score"]]
        master = master.merge(crossmatch, how="left", on="up_code")
        matched = master["lat"].notna().sum()
        print(f"Plant crossmatch: {matched}/{len(master)} UPs got coordinates "
              f"(see scripts/crossmatch_power_plants_up.py for match-rate caveats by technology).")
    else:
        master["lat"] = pd.NA
        master["lon"] = pd.NA

    unmatched = master["agent_name"].isna().sum()
    if unmatched:
        print(f"Warning: {unmatched}/{len(master)} UPs have no matching agent "
              f"(stale OMIE agent list, or edge-case code). Proceeding anyway.")

    master.to_csv(PROCESSED_DIR / "up_master.csv", index=False, encoding="utf-8")
    master.to_json(PROCESSED_DIR / "up_master.json", orient="records", force_ascii=False, indent=2)
    print(f"up_master.csv / up_master.json: {len(master)} rows")
    return master


if __name__ == "__main__":
    build()
