"""
For every merged plant (power_plants.csv), find its nearest REE grid-access
node (ree_grid_nodes.csv) by straight-line distance. This is NOT a verified
electrical connection -- there is no public bulk dataset anywhere that links
a plant to the node/substation it actually wires into (checked: REE's own
access-capacity map, CNMC's capacity maps, and MITECO's ELECTRA/RAIPEE
export all publish aggregate capacity or installation records, never a
named plant-to-node link; the only source type that reliably names a real
connection point is a project's own environmental/administrative approval
dossier, e.g. a CNMC resolution -- those exist only as scattered per-project
PDFs with no index, not something this script can bulk-fetch).

Spot-checked once against real ground truth: a CNMC resolution confirms
"FOTOVOLTAICA NÚÑEZ DE BALBOA" (499.8MW) connects to the Bienvenida 400kV
substation -- this script's nearest-node guess for that same plant,
computed independently, is also Bienvenida 400kV (13.6km), which is the
one case in this project with real confirmation. Treat every other row as
an unverified, nearest-point-in-space inference only.

Usage: python scripts/nearest_grid_node.py
"""

from __future__ import annotations

import csv
import json
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"

FIELDS = [
    "plant_id", "name", "technology_group", "mw",
    "nearest_node_id", "nearest_node_name", "nearest_node_voltage_kv",
    "nearest_node_matched_osm", "distance_km",
]


def _haversine_km(lat1, lon1, lat2, lon2) -> float:
    dlat, dlon = radians(lat2 - lat1), radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * 6371 * asin(sqrt(a))


def build() -> list[dict]:
    with (PROCESSED_DIR / "power_plants.csv").open(encoding="utf-8") as f:
        plants = list(csv.DictReader(f))
    with (PROCESSED_DIR / "ree_grid_nodes.csv").open(encoding="utf-8") as f:
        nodes = list(csv.DictReader(f))

    rows = []
    for plant in plants:
        if not plant["lat"] or not plant["lon"]:
            continue
        plat, plon = float(plant["lat"]), float(plant["lon"])
        best = None
        best_dist = None
        for node in nodes:
            d = _haversine_km(plat, plon, float(node["lat"]), float(node["lon"]))
            if best_dist is None or d < best_dist:
                best_dist, best = d, node
        rows.append({
            "plant_id": plant["plant_id"],
            "name": plant["name"],
            "technology_group": plant["technology_group"],
            "mw": plant["mw"],
            "nearest_node_id": best["node_id"],
            "nearest_node_name": best["name"],
            "nearest_node_voltage_kv": best["voltage_kv"],
            "nearest_node_matched_osm": best["matched_osm_substation"] == "True",
            "distance_km": round(best_dist, 2),
        })

    out_csv = PROCESSED_DIR / "plant_nearest_node.csv"
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    out_json = PROCESSED_DIR / "plant_nearest_node.json"
    out_json.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    print(f"plant_nearest_node.csv/.json: {len(rows)} plants, nearest of {len(nodes)} REE grid nodes each.")
    return rows


if __name__ == "__main__":
    build()
