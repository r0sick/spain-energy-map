"""
Attach coordinates to curtailed UPs for map display, via the SAME
plant cross-match already used for the plant layer
(power_plants_up_crossmatch.csv) -- not a new, unverified link. There is
no grid-connection dataset telling us which substation a given generation
unit actually connects to, so this deliberately shows curtailment at the
PLANT level, not attributed to any substation: inventing a plant-to-
substation link via geographic proximity would be guessing at electrical
topology, which proximity does not reliably reflect.

Must run after fetch_curtailment_by_agent.py (needs its curtailment_by_up.csv,
even though that file itself isn't committed to git) and after
crossmatch_power_plants_up.py (needs power_plants_up_crossmatch.csv). Only
UPs that are BOTH curtailed AND plant-matched show up here -- a small,
honest subset, not an estimate for all curtailed capacity.

Usage: python scripts/curtailment_by_plant.py
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"


def build() -> pd.DataFrame:
    by_up_path = PROCESSED_DIR / "curtailment_by_up.csv"
    if not by_up_path.exists():
        raise FileNotFoundError(
            f"{by_up_path} not found -- run fetch_curtailment_by_agent.py first "
            "(this script reads its per-UP output before that file is discarded)."
        )

    long = pd.read_csv(by_up_path, parse_dates=["date"])
    period_hours = long["date"].nunique() * 24

    curtailed = long[long["sentido"] == "Bajar"].copy()
    curtailed["mwh"] = curtailed["mwh"].abs()
    per_up = curtailed.groupby("up_code")["mwh"].sum().reset_index()
    per_up = per_up.rename(columns={"mwh": "curtailed_mwh"})

    # plant_id is carried through so the frontend can match a curtailment
    # row to the SAME marker power_plants.json already renders (by that
    # source's own element id, prefixed REE:/OSM:) -- enriching that
    # marker's existing popup instead of drawing a second, separately-
    # clickable shape on top of it (which earlier testing showed is
    # ambiguous: a hollow ring and a filled dot at the same point fight
    # over which one answers a click).
    crossmatch = pd.read_csv(PROCESSED_DIR / "power_plants_up_crossmatch.csv")[
        ["up_code", "lat", "lon", "match_score", "plant_id", "plant_name"]
    ]
    master = pd.read_csv(PROCESSED_DIR / "up_master.csv")[
        ["up_code", "name_long", "agent_name", "technology_group", "mw_max"]
    ]

    plants = per_up.merge(crossmatch, how="inner", on="up_code").merge(master, how="left", on="up_code")
    plants["capacity_mwh_period"] = plants["mw_max"] * period_hours
    plants["curtailment_intensity_pct"] = (
        plants["curtailed_mwh"] / plants["capacity_mwh_period"] * 100
    ).round(2)
    plants = plants.sort_values("curtailment_intensity_pct", ascending=False)

    out_path = PROCESSED_DIR / "curtailment_by_plant.json"
    # Some UPs in up_master.csv genuinely have no agent_name (e.g. cross-border
    # balancing actions) -- a real, legitimate NaN, not a join bug. But
    # pandas' NaN survives into to_dict() as float('nan'), and json.dumps
    # writes that as a bare `NaN` token by default: valid for Python's own
    # reader, but not valid JSON, so a browser's strict JSON.parse throws and
    # silently kills the whole curtailment layer (found by testing in a real
    # browser -- the page's own .catch swallowed the error with no rings ever
    # drawn and no console output). `.where(pd.notnull(df), None)` alone does
    # NOT fix this -- pandas coerces the replacement back to NaN to keep a
    # float column numeric (confirmed separately while building the monthly
    # history script). Casting to object dtype first is what actually makes
    # None stick, which is what becomes JSON `null`.
    records = plants.astype(object).where(pd.notnull(plants), None).to_dict(orient="records")
    out_path.write_text(
        json.dumps(records, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    print(f"{out_path.name}: {len(plants)} curtailed UPs with a matched location "
          f"(out of {len(per_up)} curtailed UPs total -- the rest have no cross-matched "
          f"coordinates, same caveat as the plant map layer).")
    return plants


if __name__ == "__main__":
    build()
