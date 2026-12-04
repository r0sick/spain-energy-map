"""
Fetch Spain's electrical grid infrastructure (substations, transmission and
distribution lines) from OpenStreetMap via the public Overpass API.

This is the same underlying data Open Infrastructure Map (openinframap.org)
renders. ODbL-licensed -- any public use must credit OpenStreetMap
contributors and share derived data under the same terms.

Deliberately NOT scheduled in CI: the public Overpass endpoint explicitly
asks automated/heavy users to self-host an instance rather than hit the
shared one on a schedule. Re-run this by hand every few months; the grid
doesn't change fast enough to need more.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw" / "osm_grid"
PROCESSED_DIR = ROOT / "data" / "processed"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
HEADERS = {"User-Agent": "spain-energy-map/0.1 (github.com/<org>/spain-energy-map)"}

SUBSTATIONS_QUERY = """
[out:json][timeout:180];
area["ISO3166-1"="ES"][admin_level=2]->.es;
(
  node["power"="substation"](area.es);
  way["power"="substation"](area.es);
);
out center tags;
"""

LINES_QUERY = """
[out:json][timeout:180];
area["ISO3166-1"="ES"][admin_level=2]->.es;
(
  way["power"="{power_value}"](area.es);
);
out geom tags;
"""


def _query(query: str, cache_name: str) -> dict:
    cache_path = RAW_DIR / cache_name
    if cache_path.exists():
        print(f"Using cached {cache_name}")
        return json.loads(cache_path.read_text(encoding="utf-8"))

    for attempt in range(3):
        r = httpx.post(OVERPASS_URL, data={"data": query}, headers=HEADERS, timeout=200)
        if r.status_code == 200:
            RAW_DIR.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(r.text, encoding="utf-8")
            return r.json()
        print(f"Attempt {attempt + 1} failed: HTTP {r.status_code}. Backing off...")
        time.sleep(15 * (attempt + 1))
    raise RuntimeError(f"Overpass query failed after 3 attempts: {cache_name}")


def fetch_substations() -> list[dict]:
    data = _query(SUBSTATIONS_QUERY, "substations.json")
    out = []
    for el in data["elements"]:
        if el["type"] == "node":
            lat, lon = el["lat"], el["lon"]
        else:  # way -> use its computed center
            lat, lon = el["center"]["lat"], el["center"]["lon"]
        tags = el.get("tags", {})
        out.append({
            "osm_id": el["id"],
            "osm_type": el["type"],
            "lat": round(lat, 5),  # ~1m precision -- plenty for this map
            "lon": round(lon, 5),
            "name": tags.get("name"),
            "voltage": tags.get("voltage"),
            "operator": tags.get("operator"),
        })

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    out_path = PROCESSED_DIR / "osm_substations.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{out_path.name}: {len(out)} substations")
    return out


def fetch_lines(power_value: str, out_name: str) -> list[dict]:
    query = LINES_QUERY.format(power_value=power_value)
    data = _query(query, f"{power_value}.json")
    out = []
    for el in data["elements"]:
        if el["type"] != "way" or "geometry" not in el:
            continue
        tags = el.get("tags", {})
        out.append({
            "osm_id": el["id"],
            "coords": [[round(pt["lat"], 5), round(pt["lon"], 5)] for pt in el["geometry"]],
            "voltage": tags.get("voltage"),
            "operator": tags.get("operator"),
            "ref": tags.get("ref"),
        })

    out_path = PROCESSED_DIR / out_name
    out_path.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{out_path.name}: {len(out)} ways")
    return out


if __name__ == "__main__":
    fetch_substations()
    fetch_lines("line", "osm_transmission_lines.json")
    fetch_lines("minor_line", "osm_distribution_lines.json")
