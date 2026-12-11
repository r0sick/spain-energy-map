"""
Fetch REE's grid-access nodes (`nudos de acceso`) -- the 220kV/400kV points
the TSO itself names as access points for new generation/demand connections.
Used here under a written authorization from REE obtained by the project
owner: this is a `ree.es` endpoint, not `georedservices.ree.es`'s ArcGIS
geoportal (`gen_spain`, fetch_ree_power_plants.py), so it sits under REE's
general Aviso Legal rather than the ArcGIS layer's own terms -- that Aviso
Legal requires authorization for reuse/extraction, which is why this was
logged as "evaluated, not integrated" until now. If that authorization is
ever withdrawn, this source needs to come out again, same caveat as the
ArcGIS layer.

Endpoint: `ree.es/es/access_grid/getnodes?vol={220,400}&group=GI` -- clean,
unauthenticated JSON, keyed by node id, e.g.:
    {"nudo": "6672", "title": "ALCORES 220", "voltage": "220",
     "lat": 37.386393585268, "lng": -5.8559410798306}
Both voltage levels combined: 427 @220kV + 161 @400kV = 588 nodes, confirmed
no id overlap between the two calls.

Usage: python scripts/fetch_ree_grid_nodes.py
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw" / "ree_grid_nodes"
PROCESSED_DIR = ROOT / "data" / "processed"
BASE_URL = "https://www.ree.es/es/access_grid/getnodes"
HEADERS = {"User-Agent": "spain-energy-map/0.1 (github.com/<org>/spain-energy-map)"}
VOLTAGES = [220, 400]

FIELDS = ["node_id", "name", "voltage_kv", "lat", "lon"]


def _fetch_voltage(vol: int) -> dict:
    cache_path = RAW_DIR / f"getnodes_{vol}.json"
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    with httpx.Client(headers=HEADERS, timeout=30) as client:
        r = client.get(BASE_URL, params={"vol": vol, "group": "GI"})
        r.raise_for_status()
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(r.text, encoding="utf-8")
    return r.json()


def fetch() -> list[dict]:
    rows = []
    for vol in VOLTAGES:
        data = _fetch_voltage(vol)
        for node in data.values():
            rows.append({
                "node_id": node["nudo"],
                "name": node["title"],
                "voltage_kv": vol,
                "lat": float(node["lat"]),
                "lon": float(node["lng"]),
            })
    rows.sort(key=lambda r: (r["voltage_kv"], r["name"]))

    import csv
    out_csv = PROCESSED_DIR / "ree_grid_nodes.csv"
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    out_json = PROCESSED_DIR / "ree_grid_nodes.json"
    out_json.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    print(f"ree_grid_nodes.csv/.json: {len(rows)} nodes "
          f"({sum(1 for r in rows if r['voltage_kv'] == 220)} @220kV, "
          f"{sum(1 for r in rows if r['voltage_kv'] == 400)} @400kV).")
    return rows


if __name__ == "__main__":
    fetch()
