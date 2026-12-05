"""
Merge the two plant-location sources into one map dataset, split by
technology rather than picking one winner:

- REE's gen_spain registry (fetch_ree_power_plants.py) for Nuclear,
  Hidráulica, Eólica, Gas/CCGT, Carbón and Cogeneración/Biomasa/Residuos:
  it's precisely geocoded (no fuzzy matching needed) and matches ESIOS
  almost exactly for Nuclear (100%) and Hidráulica (100%). See README for
  the full comparison.
- OSM (fetch_osm_power_plants.py) for Solar, Otros and
  Almacenamiento/Híbridas: Solar because REE's registry is frozen at
  February 2023 (every single record shares that exact modification date
  -- confirmed, not inferred) and Spain's solar fleet roughly doubled
  since then, so REE only covers 42% of ESIOS's current solar capacity
  (OSM covers 59% -- still incomplete, but not frozen in time); Otros and
  Almacenamiento because REE's registry barely has these at all (its own
  "Otros" bucket is 2 rows / 4.8MW total, and it has no storage category),
  while OSM actually has them -- mostly non-peninsular diesel/oil thermal
  plants (Canary/Balearic islands, off the mainland grid REE's registry is
  scoped to) and battery storage.

No per-plant deduplication is needed across the two sources: each
technology_group is drawn from exactly one source, never both, so there is
no physical plant that could appear twice under this split. (Checked
anyway -- see README -- a handful of OSM solar plants sit within 1km of a
REE non-solar plant, but in every case checked, they're genuinely two
different installations sharing a substation/site, e.g. solar built next
to an existing wind farm, not the same plant double-counted.)

Both source files are already filtered to >=5MW and already deduplicated
internally (REE's own near-duplicate phase-splits are legitimate separate
units, not inflated counts -- see README) before reaching this script.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"

# Almacenamiento has no REE counterpart at all (its tecnologia list has no
# storage category -- a pre-battery-era registry), so OSM is the only
# source for it. "Otros" is deliberately NOT sourced from OSM despite
# looking similarly uncovered by REE (whose own "Otros" bucket is 2 rows /
# 4.8MW): checked by proximity, and OSM's "Otros" entries (mostly
# non-peninsular diesel/fuel-oil plants, e.g. "Central Térmica Barranco de
# Tirajana") turned out to be the SAME physical plants REE already lists
# under Gas/Ciclo Combinado or Fuel-gas (e.g. "BARRANCO DE TIRAJANA 1, GAS
# 1", 60m away, comparable MW) -- REE just classifies island thermal plants
# by fuel/cycle type rather than bucketing them as "other". Including both
# would double-count real capacity, not add coverage.
OSM_SOURCED_GROUPS = {"Solar", "Almacenamiento / Híbridas"}

FIELDS = [
    "plant_id", "source", "name", "technology_group", "mw", "lat", "lon",
    "operator", "municipio", "provincia", "method", "osm_type", "minetur_code",
]


def build() -> list[dict]:
    rows = []

    with (PROCESSED_DIR / "ree_power_plants.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["technology_group"] in OSM_SOURCED_GROUPS:
                continue
            rows.append({
                "plant_id": f"REE:{r['ree_id']}",
                "source": "REE",
                "name": r["name"],
                "technology_group": r["technology_group"],
                "mw": round(float(r["mw"]), 2),
                "lat": float(r["lat"]),
                "lon": float(r["lon"]),
                "operator": None,
                "municipio": r["municipio"],
                "provincia": r["provincia"],
                "method": None,
                "osm_type": None,
                "minetur_code": r["minetur_code"] or None,
            })

    with (PROCESSED_DIR / "osm_power_plants.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["technology_group"] not in OSM_SOURCED_GROUPS:
                continue
            rows.append({
                "plant_id": f"OSM:{r['osm_id']}",
                "source": "OSM",
                "name": r["name"],
                "technology_group": r["technology_group"],
                "mw": round(float(r["mw"]), 2),
                "lat": float(r["lat"]),
                "lon": float(r["lon"]),
                "operator": r["operator"] or None,
                "municipio": None,
                "provincia": None,
                "method": r["method"] or None,
                "osm_type": r["osm_type"] or None,
                "minetur_code": None,
            })

    rows.sort(key=lambda r: r["mw"], reverse=True)

    out_csv = PROCESSED_DIR / "power_plants.csv"
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    map_fields = [
        "plant_id", "source", "name", "technology_group", "mw", "lat", "lon",
        "operator", "municipio", "provincia", "method", "osm_type", "minetur_code",
    ]
    slim = [{k: r[k] for k in map_fields} for r in rows]
    out_json = PROCESSED_DIR / "power_plants.json"
    out_json.write_text(json.dumps(slim, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    by_source = {}
    for r in rows:
        by_source.setdefault(r["source"], [0, 0.0])
        by_source[r["source"]][0] += 1
        by_source[r["source"]][1] += r["mw"]
    print(f"power_plants.csv/.json: {len(rows)} plants >= 5 MW total.")
    for src, (count, mw) in by_source.items():
        print(f"  {src}: {count} plants, {mw:,.0f} MW")
    return rows


if __name__ == "__main__":
    build()
