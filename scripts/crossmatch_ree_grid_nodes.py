"""
Cross-match REE's grid-access nodes (fetch_ree_grid_nodes.py) against OSM's
substations (fetch_osm_grid.py), purely by proximity -- there's no shared id
between the two sources, so a node is "matched" if an OSM substation sits
within MATCH_RADIUS_KM of it, same methodology the README already used to
report ~85% mutual overlap before this was integrated.

The ~10-15% of REE nodes with no nearby OSM substation are the interesting
ones: several are named after a specific plant (e.g. "SAUCELLE 220" for the
Saucelle hydro plant), suggesting these are generation-interconnection
points rather than general substations OSM contributors would separately
map -- not a data-quality problem in either source, just two different
things being named.

Usage: python scripts/crossmatch_ree_grid_nodes.py
"""

from __future__ import annotations

import csv
import json
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"
MATCH_RADIUS_KM = 1.0

FIELDS = ["node_id", "name", "voltage_kv", "lat", "lon", "matched_osm_substation", "match_distance_km"]


def _haversine_km(lat1, lon1, lat2, lon2) -> float:
    dlat, dlon = radians(lat2 - lat1), radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * 6371 * asin(sqrt(a))


def crossmatch() -> list[dict]:
    with (PROCESSED_DIR / "ree_grid_nodes.csv").open(encoding="utf-8") as f:
        nodes = list(csv.DictReader(f))

    substations = json.loads((PROCESSED_DIR / "osm_substations.json").read_text(encoding="utf-8"))

    rows = []
    unmatched_count = 0
    for node in nodes:
        lat, lon = float(node["lat"]), float(node["lon"])
        best_dist = None
        for sub in substations:
            d = _haversine_km(lat, lon, sub["lat"], sub["lon"])
            if best_dist is None or d < best_dist:
                best_dist = d
        matched = best_dist is not None and best_dist <= MATCH_RADIUS_KM
        if not matched:
            unmatched_count += 1
        rows.append({
            "node_id": node["node_id"],
            "name": node["name"],
            "voltage_kv": node["voltage_kv"],
            "lat": lat,
            "lon": lon,
            "matched_osm_substation": matched,
            "match_distance_km": round(best_dist, 3) if best_dist is not None else None,
        })

    out_csv = PROCESSED_DIR / "ree_grid_nodes.csv"
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    out_json = PROCESSED_DIR / "ree_grid_nodes.json"
    out_json.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    matched_pct = (len(rows) - unmatched_count) / len(rows) * 100
    print(f"ree_grid_nodes.csv/.json: {len(rows)} nodes, {matched_pct:.1f}% matched to an OSM "
          f"substation within {MATCH_RADIUS_KM}km ({unmatched_count} unmatched).")
    return rows


if __name__ == "__main__":
    crossmatch()
