"""
Fetch Spain's 50 provinces plus Ceuta and Melilla as boundary polygons, for
the map's "Provincias" reference layer -- same purely-visual role as
regions.geojson (fetch_osm_regions.py), just one administrative level down,
so e.g. Alicante / Valencia / Castellón show up as three separate outlines
within the Comunidad Valenciana instead of one.

Source: Natural Earth's admin-1 states/provinces dataset (10m resolution --
needed for Spain specifically; the 50m/110m versions only subdivide a
handful of large countries and drop Spain entirely, confirmed by
inspection), not Nominatim this time -- fetching 52 provinces one at a time
through Nominatim's ~1 req/s policy would take a minute-plus and add 52
points of failure for no benefit, when Natural Earth already ships the
whole file pre-assembled, public domain (no permission needed, per
https://www.naturalearthdata.com/about/terms-of-use/), and small enough
(~340KB for just Spain's features) that no server-side simplification is
needed before writing it out.

Usage: python scripts/fetch_osm_provinces.py
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw" / "natural_earth"
PROCESSED_DIR = ROOT / "data" / "processed"
SOURCE_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_1_states_provinces.geojson"


def fetch() -> list[dict]:
    cache_path = RAW_DIR / "ne_10m_admin_1.geojson"
    if cache_path.exists():
        print("Using cached ne_10m_admin_1.geojson")
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    else:
        with httpx.Client(timeout=60, follow_redirects=True) as client:
            r = client.get(SOURCE_URL)
            r.raise_for_status()
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(r.text, encoding="utf-8")
        data = r.json()

    spain = [f for f in data["features"] if f["properties"].get("admin") == "Spain"]

    features = []
    for f in spain:
        p = f["properties"]
        features.append({
            "type": "Feature",
            "properties": {
                "name": p.get("name"),
                "type": "Ciudad Autónoma" if p.get("type_en") == "Autonomous City" else "Provincia",
                "comunidad_autonoma": p.get("region"),
            },
            "geometry": f["geometry"],
        })

    out = {"type": "FeatureCollection", "features": features}
    out_path = PROCESSED_DIR / "provinces.geojson"
    out_path.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"provinces.geojson: {len(features)} provinces/ciudades autónomas, "
          f"{out_path.stat().st_size:,} bytes.")
    return features


if __name__ == "__main__":
    fetch()
