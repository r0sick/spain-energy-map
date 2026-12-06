"""
Fetch Spain's 17 Comunidades Autónomas + 2 Ciudades Autónomas (Ceuta,
Melilla) as simplified boundary polygons, purely for a visual reference
layer on the map -- no data is attached to them, no filtering reads them.

Source: OpenStreetMap's administrative boundary relations (admin_level=4 for
the Comunidades Autónomas, admin_level=6 city-level for Ceuta/Melilla),
resolved and returned pre-assembled as GeoJSON by the public Nominatim
search API (`polygon_geojson=1`) -- this avoids re-implementing OSM's
multipolygon ring-assembly algorithm ourselves just to draw an outline.
Same ODbL/attribution terms as the rest of this project's OSM data.
`polygon_threshold=0.01` asks Nominatim to simplify (Douglas-Peucker, ~1km
tolerance) server-side: the full-detail coastline of a region this size is
hundreds of KB and total overkill for a reference outline on a Spain-wide
map.

Nominatim's usage policy caps automated use at ~1 request/second and wants a
real identifying User-Agent -- 19 requests total, so this is run by hand
occasionally, same as the Overpass-based fetch scripts, not scheduled in CI.

Usage: python scripts/fetch_osm_regions.py
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw" / "osm_regions"
PROCESSED_DIR = ROOT / "data" / "processed"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
HEADERS = {"User-Agent": "spain-energy-map/0.1 (github.com/<org>/spain-energy-map)"}

# (query sent to Nominatim, display name for the map, type label)
REGIONS = [
    ("Andalucía, España", "Andalucía", "Comunidad Autónoma"),
    ("Aragón, España", "Aragón", "Comunidad Autónoma"),
    ("Principado de Asturias, España", "Asturias", "Comunidad Autónoma"),
    ("Illes Balears, España", "Islas Baleares", "Comunidad Autónoma"),
    ("Canarias, España", "Canarias", "Comunidad Autónoma"),
    ("Cantabria, España", "Cantabria", "Comunidad Autónoma"),
    ("Castilla y León, España", "Castilla y León", "Comunidad Autónoma"),
    ("Castilla-La Mancha, España", "Castilla-La Mancha", "Comunidad Autónoma"),
    ("Cataluña, España", "Cataluña", "Comunidad Autónoma"),
    ("Comunitat Valenciana, España", "Comunidad Valenciana", "Comunidad Autónoma"),
    ("Extremadura, España", "Extremadura", "Comunidad Autónoma"),
    ("Galicia, España", "Galicia", "Comunidad Autónoma"),
    ("Comunidad de Madrid, España", "Madrid", "Comunidad Autónoma"),
    ("Región de Murcia, España", "Murcia", "Comunidad Autónoma"),
    ("Comunidad Foral de Navarra, España", "Navarra", "Comunidad Autónoma"),
    ("País Vasco, España", "País Vasco", "Comunidad Autónoma"),
    ("La Rioja, España", "La Rioja", "Comunidad Autónoma"),
    ("Ceuta, España", "Ceuta", "Ciudad Autónoma"),
    ("Melilla, España", "Melilla", "Ciudad Autónoma"),
]


def fetch_one(query: str) -> dict | None:
    cache_path = RAW_DIR / (query.split(",")[0].strip().lower().replace(" ", "_") + ".json")
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    with httpx.Client(headers=HEADERS, timeout=30) as client:
        r = client.get(NOMINATIM_URL, params={
            "q": query,
            "format": "jsonv2",
            "polygon_geojson": 1,
            "polygon_threshold": 0.01,
            "limit": 1,
        })
        r.raise_for_status()
        results = r.json()
    time.sleep(1.1)  # Nominatim usage policy: max ~1 req/s

    if not results:
        print(f"  WARNING: no result for {query!r}")
        return None
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(results[0], ensure_ascii=False), encoding="utf-8")
    return results[0]


def fetch() -> list[dict]:
    features = []
    for query, display_name, type_label in REGIONS:
        result = fetch_one(query)
        if result is None:
            continue
        geom = result.get("geojson")
        if not geom or result.get("category") != "boundary":
            print(f"  WARNING: {query!r} resolved to a non-boundary result "
                  f"({result.get('category')}/{result.get('type')}), skipping")
            continue
        features.append({
            "type": "Feature",
            "properties": {"name": display_name, "type": type_label},
            "geometry": geom,
        })
        print(f"  {display_name}: {geom['type']}, "
              f"{len(json.dumps(geom)):,} bytes of geometry")

    out = {"type": "FeatureCollection", "features": features}
    out_path = PROCESSED_DIR / "regions.geojson"
    out_path.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"regions.geojson: {len(features)}/{len(REGIONS)} regions, "
          f"{out_path.stat().st_size:,} bytes total.")
    return features


if __name__ == "__main__":
    fetch()
