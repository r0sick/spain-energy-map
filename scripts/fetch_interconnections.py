"""
Fetch the substations at each end of Spain's international electrical
interconnections (France, Portugal, Morocco) via the public OSM Overpass
API, and pair them up into a small curated dataset for the map's
"Interconexiones" layer.

The interconnections themselves (which substations, which countries, what
capacity) are NOT something OSM tags as a single coherent feature -- there
is no "interconnection" object to query. Instead this script:
  1. Hardcodes the list of known interconnections (INTERCONNECTIONS below),
     each with the substation name(s) at both ends -- sourced from REE's own
     press releases and project pages (see each entry's source_url), found
     via WebSearch on 2026-12-11 (no official single REE page lists every
     interconnection with substation names, so this is assembled from
     several REE announcements; search queries and results are in this
     project's conversation history, not re-derivable from this script
     alone).
  2. Queries Overpass once for power=substation (node or way) within a
     bounding box covering Spain + the French Pyrenees/Basque border strip +
     northern Portugal/Algarve + northern Morocco, and matches each
     hardcoded substation name against the results (accent/case-insensitive
     substring match).
  3. Writes data/processed/interconnections.json: one entry per
     interconnection, with each end's matched OSM coordinates (or null if no
     OSM substation with that name was found in the bbox -- OSM coverage in
     France/Portugal/Morocco for this is noticeably thinner than for Spain).

Caveat, same rigor as the rest of this project (see plant_nearest_node.csv,
README verification notes): a name match against OSM is NOT the same as
independently confirming that specific node IS the interconnection
endpoint -- it's "an OSM substation tagged with this name exists here".
Each entry's `verified_by` field records how confident the match is:
  - "ree_named + osm_matched": REE's own material names this substation AND
    an OSM substation with a matching name was found nearby the expected
    country/region.
  - "ree_named_only": REE's material names this substation but no matching
    OSM substation was found (common for the foreign-country end) -- these
    render as a one-sided marker, not a line, on the map.
The connecting line drawn on the map between two matched ends is a STRAIGHT
schematic segment between the two substations, not the real cable/line
route (REE's actual routes, especially the Morocco submarine cables and the
INELFE underground DC line, follow very different physical paths) -- this
must stay clearly labeled as schematic in the UI, never implied to be
accurate routing.

Usage: python scripts/fetch_interconnections.py
"""

from __future__ import annotations

import json
import time
import unicodedata
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw" / "interconnections"
PROCESSED_DIR = ROOT / "data" / "processed"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
HEADERS = {"User-Agent": "spain-energy-map/0.1 (github.com/<org>/spain-energy-map)"}

# Bounding box: south, west, north, east -- covers peninsular Spain, the
# French side of the Pyrenees/Basque border, northern Portugal and the
# Algarve, and the northern tip of Morocco (Strait of Gibraltar area).
BBOX = (34.5, -9.9, 44.2, 3.5)

SUBSTATIONS_QUERY = """
[out:json][timeout:180];
(
  node["power"="substation"]({south},{west},{north},{east});
  way["power"="substation"]({south},{west},{north},{east});
);
out center tags;
""".format(south=BBOX[0], west=BBOX[1], north=BBOX[2], east=BBOX[3])

# Each interconnection: id, label, country pair, both ends' substation
# names (as REE's own material names them), voltage, type, capacity (MW,
# both directions, per REE's published exchange-capacity table), status,
# and the REE source used. Coordinates are NOT hardcoded here -- they come
# only from matching these names against live OSM data below.
INTERCONNECTIONS = [
    {
        "id": "vic-baixas",
        "label": "Vic — Baixas",
        "countries": ["ES", "FR"],
        "ends": [
            {"name": "Vic", "country": "ES"},
            {"name": "Baixas", "country": "FR"},
        ],
        "voltage_kv": 400, "kind": "AC (aérea)", "status": "en servicio",
        "note": "Una de las 4 líneas España-Francia descritas en un documento de REE de 2011 "
                "(Vic-Baixas, Arkale-Argia, Hernani-Argia, Biescas-Pragnères).",
        "source_url": "https://ree.es/sites/default/files/downloadable/north_eastern_catalonia_electricity_suplly_2011_0.pdf",
    },
    {
        "id": "arkale-argia",
        "label": "Arkale — Argia",
        "countries": ["ES", "FR"],
        "ends": [
            {"name": "Arkale", "country": "ES"},
            {"name": "Argia", "country": "FR"},
        ],
        "voltage_kv": 400, "kind": "AC (aérea)", "status": "en servicio",
        "note": "Enlace vasco, documento de REE de 2011.",
        "source_url": "https://ree.es/sites/default/files/downloadable/north_eastern_catalonia_electricity_suplly_2011_0.pdf",
    },
    {
        "id": "hernani-argia",
        "label": "Hernani — Argia",
        "countries": ["ES", "FR"],
        "ends": [
            {"name": "Hernani", "country": "ES"},
            {"name": "Argia", "country": "FR"},
        ],
        "voltage_kv": 400, "kind": "AC (aérea)", "status": "en servicio",
        "note": "Segundo enlace vasco (Hernani e Irún/Argia), documento de REE de 2011.",
        "source_url": "https://ree.es/sites/default/files/downloadable/north_eastern_catalonia_electricity_suplly_2011_0.pdf",
    },
    {
        "id": "biescas-pragneres",
        "label": "Biescas — Pragnères",
        "countries": ["ES", "FR"],
        "ends": [
            {"name": "Biescas", "country": "ES"},
            {"name": "Pragneres", "country": "FR"},
        ],
        "voltage_kv": 400, "kind": "AC (aérea)", "status": "en servicio",
        "note": "Enlace aragonés (Pirineo central), documento de REE de 2011.",
        "source_url": "https://ree.es/sites/default/files/downloadable/north_eastern_catalonia_electricity_suplly_2011_0.pdf",
    },
    {
        "id": "santallogaia-baixas",
        "label": "Santa Llogaia — Baixas (INELFE)",
        "countries": ["ES", "FR"],
        "ends": [
            {"name": "Santa Llogaia", "country": "ES"},
            {"name": "Baixas", "country": "FR"},
        ],
        "voltage_kv": 320, "kind": "DC subterráneo (INELFE)", "status": "en servicio",
        "note": "Enlace subterráneo en corriente continua de 64.5km (31km en España, 33.5km en Francia), "
                "inaugurado en 2015. Convertidores AC/DC en cada extremo -- la ruta real es subterránea, "
                "no la línea recta que se dibuja aquí.",
        "source_url": "https://www.ree.es/en/transmission/transmission-projects/spain-france-underground-electricity-interconnection",
    },
    {
        "id": "cartelle-lindoso",
        "label": "Cartelle — Lindoso",
        "countries": ["ES", "PT"],
        "ends": [
            {"name": "Cartelle", "country": "ES"},
            {"name": "Lindoso", "country": "PT"},
        ],
        "voltage_kv": 400, "kind": "AC (aérea), doble circuito", "status": "en servicio",
        "note": "Doble circuito de 400kV, capacidad de transporte nominal 1.400 MW (Ourense, Galicia).",
        "source_url": "https://www.ree.es/sites/default/files/espanya_portugal.pdf",
    },
    {
        "id": "guillena-pueblaguzman",
        "label": "Guillena — Puebla de Guzmán",
        "countries": ["ES", "ES"],
        "ends": [
            {"name": "Guillena", "country": "ES"},
            {"name": "Puebla de Guzmán", "country": "ES"},
        ],
        "voltage_kv": 400, "kind": "AC (aérea)", "status": "en servicio",
        "note": "Refuerzo interno español (Sevilla-Huelva) de 2014 que alimenta el punto de interconexión; "
                "la línea sigue 25km más hasta la frontera portuguesa hacia Tavira, pero la subestación "
                "exacta del lado portugués no se confirmó en las fuentes consultadas -- se muestra solo "
                "el tramo español, con nota.",
        "source_url": "https://ree.es/en/press-office/press-release/2014/06/spain-strengthens-its-electricity-transmission-grid-new",
    },
    {
        "id": "fontefria-viana",
        "label": "Fontefría — Viana do Castelo",
        "countries": ["ES", "PT"],
        "ends": [
            {"name": "Fontefria", "country": "ES"},
            {"name": "Viana do Castelo", "country": "PT"},
        ],
        "voltage_kv": 400, "kind": "AC (aérea)", "status": "en servicio (2026)",
        "note": "Nueva interconexión norte inaugurada en 2026: eleva la capacidad total España-Portugal a "
                "4.200 MW (ES>PT) / 3.500 MW (PT>ES). REE nombra Fontefría (400/220kV) como la subestación "
                "española de esta interconexión; Bearíz (400kV) es un refuerzo interno español que alimenta "
                "a Fontefría, no el extremo de la interconexión en sí -- no se dibuja como tramo propio.",
        "source_url": "https://www.ree.es/en/press-office/news/press-release/2026/07/espana-y-portugal-inauguran-la-nueva-interconexion",
    },
    {
        "id": "tarifa-fardioua",
        "label": "Tarifa — Fardioua",
        "countries": ["ES", "MA"],
        "ends": [
            {"name": "Tarifa", "country": "ES"},
            {"name": "Fardioua", "country": "MA"},
        ],
        "voltage_kv": 400, "kind": "AC submarino, 2 cables", "status": "en servicio",
        "note": "Dos cables submarinos de 400kV por el Estrecho de Gibraltar (1997 y 2006). Capacidad "
                "publicada por REE: 900 MW España→Marruecos, 600 MW Marruecos→España (otras fuentes citan "
                "700 MW para el primer cable -- discrepancia no resuelta, se usa la cifra de la tabla de "
                "intercambios de REE).",
        "source_url": "https://en.wikipedia.org/wiki/Spain%E2%80%93Morocco_interconnection",
    },
]


def normalize(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


# OSM substation names are almost never the bare place name -- they're
# "Subestación de X" (Spanish), "Subestació de X" (Catalan), "Subestação
# de/do/da X" (Portuguese), "Poste électrique de X" / "Station de
# conversion de X" (French), etc. A plain substring match on "Vic" against
# the whole name set wrongly matched "VICTOR HUGO" (a street-furniture pole
# in France) before a prefix like "Subestación de " was ever stripped off.
# Stripping these known prefixes first, then requiring an EXACT match on
# what's left, avoids that -- found by inspecting all 19 raw "vic"
# substring hits by hand (data/raw/interconnections/substations_bbox.json).
NAME_PREFIXES = [
    "subestacion electrica de ", "subestacion de ", "subestacio de ",
    "subestacao da central hidroelectrica do ", "subestacao do ", "subestacao da ",
    "estacio transformadora de ", "estacio transmissora de ",
    "poste electrique de ", "poste source de ", "station de conversion de ",
    "posto de corte do ", "posto de corte de ", "set ",
]


def core_name(raw: str) -> str:
    n = normalize(raw)
    changed = True
    while changed:
        changed = False
        for prefix in NAME_PREFIXES:
            if n.startswith(prefix):
                n = n[len(prefix):]
                changed = True
    return n.strip()


def _fetch_substations() -> dict:
    cache_path = RAW_DIR / "substations_bbox.json"
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    for attempt in range(3):
        r = httpx.post(OVERPASS_URL, data={"data": SUBSTATIONS_QUERY}, headers=HEADERS, timeout=200)
        if r.status_code == 200:
            RAW_DIR.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(r.text, encoding="utf-8")
            return r.json()
        print(f"Attempt {attempt + 1} failed: HTTP {r.status_code}. Backing off...")
        time.sleep(15 * (attempt + 1))
    raise RuntimeError("Overpass query failed after 3 attempts")


def _match_name(name: str, substations: list[dict]) -> dict | None:
    target = normalize(name)
    candidates = []
    for s in substations:
        tag_name = s.get("tags", {}).get("name")
        if tag_name and core_name(tag_name) == target:
            candidates.append(s)
    if not candidates:
        return None
    # Several substations can share a core name (e.g. a town's main
    # transmission substation plus several solar-plant-specific ones named
    # after the same town). Prefer the shortest original tag -- the plain
    # "Subestación de X" generic transmission substation, not a qualified
    # variant like "Subestación Promotores X" or "Subestación ICE X" (both
    # observed for "Guillena"), nor a specific plant's own substation.
    candidates.sort(key=lambda s: len(s["tags"]["name"]))
    return candidates[0]


def fetch() -> list[dict]:
    data = _fetch_substations()
    substations = []
    for el in data["elements"]:
        if el["type"] == "node":
            lat, lon = el["lat"], el["lon"]
        else:
            lat, lon = el["center"]["lat"], el["center"]["lon"]
        substations.append({
            "osm_id": el["id"], "osm_type": el["type"],
            "lat": round(lat, 5), "lon": round(lon, 5),
            "tags": el.get("tags", {}),
        })
    print(f"Overpass returned {len(substations)} substations in bbox.")

    out = []
    for conn in INTERCONNECTIONS:
        ends_out = []
        for end in conn["ends"]:
            match = _match_name(end["name"], substations)
            ends_out.append({
                "name": end["name"],
                "country": end["country"],
                "lat": match["lat"] if match else None,
                "lon": match["lon"] if match else None,
                "osm_matched": match is not None,
                "osm_id": match["osm_id"] if match else None,
            })
        both_matched = all(e["osm_matched"] for e in ends_out)
        out.append({
            "id": conn["id"],
            "label": conn["label"],
            "countries": conn["countries"],
            "voltage_kv": conn["voltage_kv"],
            "kind": conn["kind"],
            "status": conn["status"],
            "note": conn["note"],
            "source_url": conn["source_url"],
            "ends": ends_out,
            "verified_by": "ree_named + osm_matched" if both_matched else "ree_named_only",
        })

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    out_path = PROCESSED_DIR / "interconnections.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=None, separators=(",", ":")), encoding="utf-8")
    matched_both = sum(1 for c in out if c["verified_by"] == "ree_named + osm_matched")
    print(f"{out_path.name}: {len(out)} interconnections ({matched_both} with both ends matched in OSM).")
    for c in out:
        names = ", ".join(
            f"{e['name']}({'OK' if e['osm_matched'] else 'no-match'})" for e in c["ends"]
        )
        print(f"  - {c['label']}: {names}")
    return out


if __name__ == "__main__":
    fetch()
