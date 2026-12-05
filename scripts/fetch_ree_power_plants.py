"""
Fetch Spain's power-generation installations from REE's own geocoded
registry: the "gen_spain" layer (id 3) of the "Esios2_gdb" FeatureServer on
REE's ArcGIS geoportal (georedservices.ree.es). This is REE's geocoded
version of the Ministry's RAIPEE/ELECTRA administrative registry -- the
same one evaluated (and rejected for licensing reasons) in an earlier
version of this project's README. Usage here is under a written
authorization from REE obtained by the project owner, NOT REE's general
"no reuse without authorization" terms -- see README's "Coordinates" section.

Unlike OSM, this needs no technology inference or capacity-unit guessing:
`tecnologia` and `mw` are both already clean, explicit fields on every
record, and `latitud`/`longitud` are given directly (no geocoding, no
fuzzy matching to get a point on the map). It also covers ALL technologies
(confirmed via the service's own distinct-value query: Nuclear, Carbón,
Ciclo combinado, Fuel-gas, Bombeo puro, Hidráulica, Eólica, Fotovoltaica,
Termosolar, Cogen/residuos/biomasa, Otras) and, crucially, the long tail of
small installations OSM's community tagging never reached -- 23,291
records here vs. ~1,650 in OSM at >=5MW, ~2,100 at any size.

Deliberately NOT scheduled in CI: same rationale as fetch_osm_grid.py and
fetch_osm_power_plants.py -- re-run by hand every few months.
"""

from __future__ import annotations

import csv
import json
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw" / "ree"
PROCESSED_DIR = ROOT / "data" / "processed"
SERVICE_URL = "https://georedservices.ree.es/arcgis_ags2/rest/services/Hosted/Esios2_gdb/FeatureServer/3/query"
PAGE_SIZE = 2000  # the service's own maxRecordCount
HEADERS = {"User-Agent": "spain-energy-map/0.1 (authorized use per REE written permission)"}

MIN_PLANT_MW = 5  # same display threshold as fetch_osm_power_plants.py

# REE's `tecnologia` -> this project's technology_group taxonomy (see
# technology_groups.py). "Fuel-gas" is REE's own combined label for legacy
# fuel-oil/gas steam plants (a handful, nearly all retired) -- mapped to
# Gas/CCGT rather than split, since REE doesn't distinguish them either.
TECNOLOGIA_TO_GROUP = {
    "Fotovoltaica": "Solar",
    "Termosolar": "Solar",
    "Eólica": "Eólica",
    "Hidráulica": "Hidráulica",
    "Bombeo puro": "Hidráulica",
    "Ciclo combinado": "Gas / Ciclo Combinado",
    "Fuel-gas": "Gas / Ciclo Combinado",
    "Carbón": "Carbón y derivados",
    "Nuclear": "Nuclear",
    "Cogen/residuos/biomasa": "Cogeneración / Biomasa / Residuos",
    "Otras": "Otros",
}

# "baja" (decommission date) uses a far-future sentinel for installations
# with no end date, rather than null -- seen as 64060588800000ms (~year
# 4000) in sampled records. Anything before this cutoff (year 2100) is a
# real decommission date.
ACTIVE_SENTINEL_CUTOFF_MS = 4102444800000  # 2100-01-01 in epoch ms


def _fetch_page(offset: int) -> list[dict]:
    params = {
        "where": "1=1",
        "outFields": "*",
        "f": "json",
        "resultOffset": offset,
        "resultRecordCount": PAGE_SIZE,
    }
    for attempt in range(3):
        r = httpx.get(SERVICE_URL, params=params, headers=HEADERS, timeout=60)
        if r.status_code == 200:
            data = r.json()
            if "error" in data:
                raise RuntimeError(f"REE API error at offset {offset}: {data['error']}")
            return data["features"]
        print(f"Attempt {attempt + 1} failed at offset {offset}: HTTP {r.status_code}. Backing off...")
        time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"REE query failed after 3 attempts at offset {offset}")


def _fetch_raw() -> list[dict]:
    cache_path = RAW_DIR / "gen_spain.json"
    if cache_path.exists():
        print("Using cached gen_spain.json")
        return json.loads(cache_path.read_text(encoding="utf-8"))

    # Total count first, so pagination has a known end rather than looping
    # on exceededTransferLimit (the JSON doesn't always set that flag
    # reliably across every ArcGIS Server version).
    count_r = httpx.get(SERVICE_URL, params={"where": "1=1", "returnCountOnly": "true", "f": "json"}, headers=HEADERS, timeout=30)
    total = count_r.json()["count"]
    print(f"gen_spain layer: {total} total records, fetching in pages of {PAGE_SIZE}...")

    features = []
    offset = 0
    while offset < total:
        page = _fetch_page(offset)
        features.extend(page)
        offset += PAGE_SIZE
        print(f"  fetched {min(offset, total)}/{total}")

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(features, ensure_ascii=False), encoding="utf-8")
    return features


def fetch() -> list[dict]:
    features = _fetch_raw()
    rows = []
    n_unmapped_tech = 0
    n_retired = 0
    for feat in features:
        attrs = feat["attributes"]
        baja = attrs.get("baja")
        is_active = baja is None or baja >= ACTIVE_SENTINEL_CUTOFF_MS
        if not is_active:
            n_retired += 1
            continue

        tecnologia = attrs.get("tecnologia")
        group = TECNOLOGIA_TO_GROUP.get(tecnologia)
        if group is None:
            n_unmapped_tech += 1
            group = "Otros"

        mw = attrs.get("mw")
        if mw is None or mw <= 0:
            continue

        lat, lon = attrs.get("latitud"), attrs.get("longitud")
        if lat is None or lon is None:
            continue

        rows.append({
            "ree_id": attrs.get("objectid"),
            "minetur_code": attrs.get("minetur"),
            "name": (attrs.get("descripcio") or "").strip() or None,
            "technology_group": group,
            "tecnologia_raw": tecnologia,
            "mw": round(float(mw), 3),
            "municipio": attrs.get("municipio"),
            "provincia": attrs.get("provincia"),
            "municipio_ine": attrs.get("municipio_ine"),
            "lat": round(lat, 5),
            "lon": round(lon, 5),
        })

    if n_unmapped_tech:
        print(f"Warning: {n_unmapped_tech} records had an unrecognized tecnologia value, grouped as Otros.")
    print(f"{n_retired} retired/decommissioned records excluded (baja date set).")

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    out_csv = PROCESSED_DIR / "ree_power_plants_all.csv"
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    ge_min = [r for r in rows if r["mw"] >= MIN_PLANT_MW]
    map_fields = ["ree_id", "minetur_code", "name", "technology_group", "mw", "municipio", "provincia", "lat", "lon"]
    slim = [{k: r[k] for k in map_fields} for r in ge_min]
    out_json = PROCESSED_DIR / "ree_power_plants.json"
    out_json.write_text(json.dumps(slim, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    ge_min_csv = PROCESSED_DIR / "ree_power_plants.csv"
    with ge_min_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(ge_min)

    total_mw_all = sum(r["mw"] for r in rows)
    total_mw_ge_min = sum(r["mw"] for r in ge_min)
    print(f"ree_power_plants_all.csv: {len(rows)} active installations, {total_mw_all:,.0f} MW total (any size).")
    print(f"ree_power_plants.csv/.json: {len(ge_min)} installations >= {MIN_PLANT_MW} MW, {total_mw_ge_min:,.0f} MW total.")
    return rows


if __name__ == "__main__":
    fetch()
