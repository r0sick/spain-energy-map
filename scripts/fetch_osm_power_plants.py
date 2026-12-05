"""
Fetch Spain's power-generation sites (not substations/lines -- see
fetch_osm_grid.py for those) from OpenStreetMap via the public Overpass API,
as `power=plant` nodes/ways/relations.

Same rationale and licensing as fetch_osm_grid.py (ODbL -- attribution
required). Deliberately NOT scheduled in CI for the same reason: the public
Overpass instance asks heavy/automated users to self-host. Re-run by hand
every few months.

Replaces Global Energy Monitor (parse_gem_power_tracker.py) as the map's
plant-location source: GEM covers ~3,900 Spanish facilities at low accuracy
for small solar/wind/hydro (see README's cross-match table), gated behind a
manual request-form download. OSM's `power=plant` tagging turned out denser
and, for named/large plants, at least as accurate -- checked by eye against
known capacities (e.g. "Central Hidroeléctrica de Aldeadávila" = 1,242.9 MW,
matches the real plant) -- and it's fetched directly, no manual step.

Filtered to >=MIN_PLANT_MW: OSM's `power=plant` tag also covers thousands of
small/unspecified-capacity solar and wind installations (individual
`power=generator`-tagged units are finer-grained still and not fetched here
at all) that would otherwise overwhelm the map. A row with NO parseable
capacity is dropped rather than assumed small -- see `parse_mw()` -- so this
is an "excluded because unknown or too small" count, not "known to be small".
"""

from __future__ import annotations

import csv
import json
import re
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw" / "osm_grid"  # same cache dir as fetch_osm_grid.py
PROCESSED_DIR = ROOT / "data" / "processed"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
HEADERS = {"User-Agent": "spain-energy-map/0.1 (github.com/<org>/spain-energy-map)"}

MIN_PLANT_MW = 5

PLANT_QUERY = """
[out:json][timeout:180];
area["ISO3166-1"="ES"][admin_level=2]->.es;
(
  node["power"="plant"](area.es);
  way["power"="plant"](area.es);
  relation["power"="plant"](area.es);
);
out center tags;
"""

# OSM's `plant:source` -> this project's technology_group taxonomy (same
# names up_master.technology_group uses -- see technology_groups.py), so the
# map and the crossmatch script can both block by technology without a
# second translation table. Anything not listed (diesel/oil backup gensets,
# multi-fuel combos like "coal;diesel;gas", blast-furnace gas, geothermal,
# wave -- all rare in Spain) falls into "Otros", same catch-all pattern as
# technology_groups.to_group().
SOURCE_TO_GROUP = {
    "solar": "Solar",
    "wind": "Eólica",
    "hydro": "Hidráulica",
    "gas": "Gas / Ciclo Combinado",
    "nuclear": "Nuclear",
    "coal": "Carbón y derivados",
    "biomass": "Cogeneración / Biomasa / Residuos",
    "biogas": "Cogeneración / Biomasa / Residuos",
    "waste": "Cogeneración / Biomasa / Residuos",
    "battery": "Almacenamiento / Híbridas",
}

_NUM_UNIT_RE = re.compile(r"^([\d.,]+)\s*([a-zA-Z]*)")
_PREFIX_RE = re.compile(
    r"^(parque e[oó]lico|parque solar( fotovoltaico)?|planta solar( fotovoltaica)?|"
    r"planta fotovoltaica|central (hidroel[eé]ctrica|t[eé]rmica|nuclear)|c\.?\s*h\.?|"
    r"c\.?\s*n\.?|c\.?\s*c\.?)\s*(de\s+|del\s+)?",
    re.IGNORECASE,
)


def parse_mw(raw: str | None) -> float | None:
    """Parse OSM's messy `plant:output:electricity` tag into MW.

    Handles: numbers with an explicit unit ("857 MW", "610 kW"), European
    decimal commas ("6,1 MW"), and semicolon-separated multi-unit plants
    ("15.9MW;15.88MW;21.35MW" -> summed). Non-numeric placeholder values
    ("yes", "no", "small_installation") mean "has some capacity but it
    isn't recorded" -- these return None, not 0, so a MIN_PLANT_MW filter
    doesn't mistake "unknown" for "too small".

    A bare number with NO unit suffix is deliberately NOT accepted as MW:
    found two real cases ("La Robla I"/"II", tagged `5000` with no unit)
    that were almost certainly meant as kW (5MW solar farms, a very common
    size for that era) -- treating it as MW would invent a fake 5,000MW
    solar plant, bigger than Spain's largest nuclear plant. OSM's own
    tagging convention expects an explicit unit for exactly this reason;
    where taggers skipped it, there's no reliable way to tell 5000 kW from
    5000 MW, so it's excluded as ambiguous rather than guessed.
    """
    if not raw:
        return None
    total = 0.0
    found = False
    for chunk in str(raw).split(";"):
        m = _NUM_UNIT_RE.match(chunk.strip())
        if not m:
            continue
        num_str, unit = m.group(1), m.group(2).lower()
        if not unit or unit == "kv":  # no unit (ambiguous) or voltage (not power)
            continue
        if "," in num_str and "." in num_str:
            num_str = num_str.replace(",", "")  # comma as thousands separator
        else:
            num_str = num_str.replace(",", ".")  # comma as European decimal
        try:
            val = float(num_str)
        except ValueError:
            continue
        if unit.startswith("kw") or unit.startswith("kva"):  # kVA treated as ~kW (apparent power)
            val /= 1000.0
        total += val
        found = True
    return total if found else None


def _clean_name(name: str) -> str:
    return _PREFIX_RE.sub("", name.strip()).strip()


def _fetch_raw() -> dict:
    cache_path = RAW_DIR / "plants.json"
    if cache_path.exists():
        print("Using cached plants.json")
        return json.loads(cache_path.read_text(encoding="utf-8"))

    for attempt in range(3):
        r = httpx.post(OVERPASS_URL, data={"data": PLANT_QUERY}, headers=HEADERS, timeout=200)
        if r.status_code == 200:
            RAW_DIR.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(r.text, encoding="utf-8")
            return r.json()
        print(f"Attempt {attempt + 1} failed: HTTP {r.status_code}. Backing off...")
        time.sleep(15 * (attempt + 1))
    raise RuntimeError("Overpass query failed after 3 attempts: plants.json")


# A plant's `power=plant` tag is sometimes duplicated onto both a relation
# (its site boundary, as a multipolygon) and one of its own member ways --
# Overpass returns both as separate top-level elements with "out center
# tags", with no structural link between them in that output mode, so this
# can only be caught heuristically: same name, close together, same-ish
# capacity. Calibrated against real examples found during development (e.g.
# "Parque Eólico Sierra de la Virgen 2" appeared as an identical-coordinate
# way+relation pair) -- kept deliberately tight (2km, 10% capacity) so it
# doesn't merge genuinely distinct, same-named plants in different
# provinces (seen too, e.g. two unrelated "Parque Eólico Loma Gorda"s).
# Residual risk: a real duplicate pair more than 2km apart (possible for a
# large, irregularly-shaped site) won't be caught and will double-count.
DEDUP_DISTANCE_KM = 2.0
DEDUP_CAPACITY_RATIO = 0.9
_TYPE_PRIORITY = {"relation": 0, "way": 1, "node": 2}


def _haversine_km(lat1, lon1, lat2, lon2) -> float:
    from math import radians, sin, cos, asin, sqrt
    dlat, dlon = radians(lat2 - lat1), radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * 6371 * asin(sqrt(a))


def _dedup(rows: list[dict]) -> list[dict]:
    by_name: dict[str, list[dict]] = {}
    for row in rows:
        by_name.setdefault(row["name"], []).append(row)

    kept = []
    dropped = 0
    for name, group in by_name.items():
        if len(group) == 1 or not name:
            kept.extend(group)
            continue
        used = [False] * len(group)
        for i, a in enumerate(group):
            if used[i]:
                continue
            cluster = [a]
            used[i] = True
            for j in range(i + 1, len(group)):
                if used[j]:
                    continue
                b = group[j]
                dist = _haversine_km(a["lat"], a["lon"], b["lat"], b["lon"])
                ratio = min(a["mw"], b["mw"]) / max(a["mw"], b["mw"])
                if dist <= DEDUP_DISTANCE_KM and ratio >= DEDUP_CAPACITY_RATIO:
                    cluster.append(b)
                    used[j] = True
            best = sorted(cluster, key=lambda r: _TYPE_PRIORITY.get(r["osm_type"], 9))[0]
            kept.append(best)
            dropped += len(cluster) - 1
    if dropped:
        print(f"Deduplicated {dropped} elements (same name, <{DEDUP_DISTANCE_KM}km apart, "
              f"capacity within {int((1 - DEDUP_CAPACITY_RATIO) * 100)}%) -- "
              "same site tagged on both a relation and a member way.")
    return kept


def fetch() -> list[dict]:
    data = _fetch_raw()
    rows = []
    n_no_capacity = 0
    for el in data["elements"]:
        tags = el.get("tags", {})
        mw = parse_mw(tags.get("plant:output:electricity"))
        if mw is None:
            n_no_capacity += 1
            continue
        if mw < MIN_PLANT_MW:
            continue
        lat, lon = (el["lat"], el["lon"]) if el["type"] == "node" else (el["center"]["lat"], el["center"]["lon"])
        source_raw = tags.get("plant:source") or ""
        rows.append({
            "osm_id": el["id"],
            "osm_type": el["type"],
            "name": tags.get("name"),
            "name_clean": _clean_name(tags["name"]) if tags.get("name") else None,
            "technology_group": SOURCE_TO_GROUP.get(source_raw, "Otros"),
            "source_raw": source_raw,
            "method": tags.get("plant:method"),
            "mw": round(mw, 2),
            "operator": tags.get("operator"),
            "lat": round(lat, 5),
            "lon": round(lon, 5),
        })

    rows = _dedup(rows)
    rows.sort(key=lambda r: r["mw"], reverse=True)

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    out_csv = PROCESSED_DIR / "osm_power_plants.csv"
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    map_fields = ["osm_id", "osm_type", "name", "technology_group", "source_raw", "method", "mw", "operator", "lat", "lon"]
    slim = [{k: r[k] for k in map_fields} for r in rows]
    out_json = PROCESSED_DIR / "osm_power_plants.json"
    out_json.write_text(json.dumps(slim, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    total_mw = sum(r["mw"] for r in rows)
    print(f"osm_power_plants.csv/.json: {len(rows)} plants >= {MIN_PLANT_MW} MW, "
          f"{total_mw:,.0f} MW total ({n_no_capacity} excluded for having no parseable capacity tag).")
    return rows


if __name__ == "__main__":
    fetch()
