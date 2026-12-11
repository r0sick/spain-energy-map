"""
Fetch the substations at each end of Spain's electrical interconnections --
international borders (France, Portugal, Morocco), island territories
(Balearics, Canary Islands) and Ceuta -- via the public OSM Overpass API,
and pair them up into a small curated dataset for the map's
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
     Checked and confirmed to NOT exist, so NOT in this list: a Melilla
     link (to either the peninsula or Morocco -- Melilla is an isolated,
     ~94%-diesel grid) and a Canarias-mainland link (Spain's own EU
     submission cites distance/cost as prohibitive; each Canary island's
     grid is isolated from the peninsula, though several now have
     inter-island links of their own, included below).
  2. Queries Overpass separately per REGIONS entry (border / baleares /
     canarias -- tight boxes, not one huge one; see the note above REGIONS
     for why a single wide box produced a real false match), and matches
     each hardcoded substation name, within its declared region only,
     against that region's results (prefix-stripped exact match, see
     core_name below).
  3. Writes data/processed/interconnections.json: one entry per
     interconnection, with each end's matched OSM coordinates (or null if no
     OSM substation with that name was found in its region -- OSM coverage
     is noticeably thinner outside mainland Spain, and several island
     substations are too new to be mapped yet).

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
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
HEADERS = {"User-Agent": "spain-energy-map/0.1 (github.com/<org>/spain-energy-map)"}

# Several island/Ceuta substations are too new, or too specific a site
# (a planned-but-unbuilt park, a quarry-adjacent site name), to be mapped
# in OSM as power=substation at all -- confirmed by inspecting each
# region's full substation list by hand, not assumed. Rather than leave
# those interconnections with no marker at all (the map would then just
# silently drop 3 of the 8 new island/Ceuta entries), this is a fallback
# PLACE-NAME geocode via the same public Nominatim API fetch_osm_regions.py
# already uses -- same ~1 req/s rate limit, same caching convention. This
# is explicitly a lower-confidence fallback: "the town/site is roughly
# here", not "the substation is exactly here". The map must show these
# with a visually distinct (hollow/dashed) marker and say so in the popup
# -- see `location_source` in the output and FALLBACK_QUERIES's queries,
# each written to disambiguate a place name that's otherwise ambiguous
# (e.g. "Torrent" alone resolves to the Valencia city, not the Ibiza one).
FALLBACK_QUERIES = {
    ("mallorca-ibiza", "Torrent"): "Torrent, Santa Eulària des Riu, Illes Balears, España",
    ("ibiza-formentera", "Torrent"): "Torrent, Santa Eulària des Riu, Illes Balears, España",
    ("mallorca-menorca-existing", "Ciutadella"): "Ciutadella de Menorca, España",
    ("mallorca-menorca-existing", "Cala Mesquida"): "Cala Mesquida, Capdepera, Illes Balears",
    ("mallorca-menorca-planned", "Lithica"): "Ciutadella de Menorca, España",
    ("algeciras-ceuta", "Virgen de Africa"): "Ceuta, España",
    ("lanzarote-fuerteventura", "Playa Blanca"): "Playa Blanca, Lanzarote",
    ("lanzarote-fuerteventura", "La Oliva"): "La Oliva, Fuerteventura, España",
    ("tenerife-lagomera", "Chio"): "Chío, Guía de Isora, Tenerife, España",
    ("tenerife-lagomera", "El Palmar"): "El Palmar, La Gomera, España",
    # No fallback query for Fardioua: no source found gives independently
    # verifiable coordinates for it (not even a consistent spelling --
    # "Ferdjioua" in French-language material), and a plain "Fardioua,
    # Morocco" Nominatim query returns nothing. Left genuinely unmatched
    # rather than guessing a nearby town.
}

# Separate, tight bounding boxes per region rather than one huge box. This
# matters beyond efficiency: a single wide box produced a real false match
# during this -- "Sant Martí" (the right end-point, a new substation near
# Alcúdia, Mallorca, for the still-unbuilt Mallorca-Menorca link) also
# matches an unrelated "SET Sant Martí" near Barcelona, ~250km away on the
# mainland. Scoping each interconnection's search to the correct region
# (below) excludes the wrong-region candidate outright, instead of relying
# on a same-region tiebreak that wouldn't help here. Same reasoning applies
# to "Torrent" (two mainland Valencia-area hits, zero relation to the real
# Ibiza substation of that name) and "El Palmar" (a common Spanish place
# name -- mainland instances must not leak into the Canarias search).
REGIONS = {
    # Mainland Spain + French Pyrenees/Basque border strip + N. Portugal/
    # Algarve + N. Morocco (Strait of Gibraltar) -- the original border-
    # interconnections box, also covers Algeciras/Ceuta.
    "border": (34.5, -9.9, 44.2, 3.5),
    # Mallorca, Menorca, Ibiza, Formentera.
    "baleares": (38.5, 1.0, 40.2, 4.5),
    # Canary Islands.
    "canarias": (27.0, -18.6, 29.6, -13.0),
}

SUBSTATIONS_QUERY = """
[out:json][timeout:180];
(
  node["power"="substation"]({south},{west},{north},{east});
  way["power"="substation"]({south},{west},{north},{east});
);
out center tags;
"""

# Each interconnection: id, label, scope, country pair, both ends'
# substation names (as REE's own material names them) plus which REGIONS
# box to search for that end, voltage, type, capacity (MW, both
# directions, per REE's published exchange-capacity table), status, and
# the REE source used. Coordinates are NOT hardcoded here -- they come
# only from matching these names against live OSM data below.
#
# `scope` groups entries for the map/legend:
#   - "frontera": international border crossing (France/Portugal/Morocco)
#   - "peninsula-insular": mainland <-> an island territory
#   - "insular": within one island group (e.g. Mallorca <-> Ibiza)
#   - "peninsula-ceuta": mainland <-> Ceuta (still domestic, but a
#     historically separate, isolated grid until 2026 -- same category of
#     thing as the island links, not a "frontera")
#
# An end's "region" (default "border" if omitted) selects which REGIONS
# box its name is searched in -- see the note above REGIONS for why this
# isn't just a global search.
INTERCONNECTIONS = [
    {
        "id": "vic-baixas",
        "label": "Vic — Baixas",
        "scope": "frontera",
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
        "scope": "frontera",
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
        "scope": "frontera",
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
        "scope": "frontera",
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
        "scope": "frontera",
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
        "scope": "frontera",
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
        "scope": "frontera",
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
        "scope": "frontera",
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
        "scope": "frontera",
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
    # ---- Islands and Ceuta: added 2026-12-11 after the user asked "I miss
    # the interconnection with the islands" -- same sourcing rigor as above.
    # Checked and genuinely does NOT exist (confirmed, not assumed -- see
    # README): Melilla has no link to the peninsula or to Morocco (isolated,
    # ~94% diesel generation); Canarias has no link to the peninsula at all
    # (Spain's own submission to the EU cites distance/cost as prohibitive).
    # Neither gets an entry here -- there is nothing to draw.
    {
        "id": "romulo-morvedre-santaponsa",
        "label": "Morvedre — Santa Ponça (Rómulo)",
        "scope": "peninsula-insular",
        "countries": ["ES", "ES"],
        "ends": [
            {"name": "Morvedre", "country": "ES", "region": "border"},
            {"name": "Santa Ponça", "country": "ES", "region": "baleares"},
        ],
        "voltage_kv": 250, "kind": "DC submarino (±250kV, proyecto Rómulo)", "status": "en servicio (2011)",
        "note": "Enlace península-Baleares: estaciones conversoras de Morvedre (400kV, Sagunto, Valencia) y "
                "Santa Ponça (220kV, Calvià, Mallorca). 400MW (2x200MW), 244km sin empalmes submarinos, "
                "profundidad máxima 1.485m.",
        "source_url": "https://www.ree.es/en/transmission/transmission-projects/mainland-balearic-islands-link",
    },
    {
        "id": "mallorca-ibiza",
        "label": "Santa Ponça — Torrent (Mallorca-Ibiza)",
        "scope": "insular",
        "countries": ["ES", "ES"],
        "ends": [
            {"name": "Santa Ponça", "country": "ES", "region": "baleares"},
            {"name": "Torrent", "country": "ES", "region": "baleares"},
        ],
        "voltage_kv": 132, "kind": "AC submarino, doble cable", "status": "en servicio (~2015)",
        "note": "2x100MW, doble cable tripolar de 126km cada uno (118km submarinos) -- el más largo del mundo "
                "en AC y el más profundo de su tipo (hasta 800m). Tramos terrestres: 3km en Mallorca hasta "
                "Santa Ponça, 5km en Ibiza hasta Torrent. La subestación de Torrent (Eivissa) no se localizó "
                "en OSM -- los únicos resultados con ese nombre en la zona balear/peninsular corresponden a "
                "lugares distintos en la Comunidad Valenciana, descartados como falsos positivos.",
        "source_url": "https://ree.es/en/transmission/transmission-projects/majorca-ibiza-link",
    },
    {
        "id": "ibiza-formentera",
        "label": "Torrent — Formentera",
        "scope": "insular",
        "countries": ["ES", "ES"],
        "ends": [
            {"name": "Torrent", "country": "ES", "region": "baleares"},
            {"name": "Formentera", "country": "ES", "region": "baleares"},
        ],
        "voltage_kv": 132, "kind": "AC submarino, doble circuito", "status": "en servicio (2024–2025)",
        "note": "5,2km en Ibiza + 4,8km en Formentera + 27,1km submarinos. Subestación nueva Formentera "
                "132/30kV (Es Ca Marí). Formentera ya cubre el 100% de su demanda vía este enlace (REE, "
                "oct-2025). Mismo problema que arriba con 'Torrent' -- no localizado en OSM.",
        "source_url": "https://www.ree.es/sites/default/files/2025-10/NP_Formentera_cubre_demanda_electrica_nuevo_enlace.pdf",
    },
    {
        "id": "mallorca-menorca-existing",
        "label": "Ciutadella — Cala Mesquida (Mallorca-Menorca)",
        "scope": "insular",
        "countries": ["ES", "ES"],
        "ends": [
            {"name": "Ciutadella", "country": "ES", "region": "baleares"},
            {"name": "Cala Mesquida", "country": "ES", "region": "baleares"},
        ],
        "voltage_kv": 132, "kind": "AC submarino tripolar", "status": "en servicio (desde 13-jul-2020)",
        "note": "41,7km de tramo submarino. Sustituyó a un cable anterior, fuera de servicio desde 2017 tras "
                "42 años en activo. No confundir con el proyecto nuevo (ver siguiente entrada) -- este ya "
                "está operativo desde 2020.",
        "source_url": "https://www.ree.es/en/press-office/press-release/2020/06/red-electrica-commissions-new-submarine-electricity-link",
    },
    {
        "id": "mallorca-menorca-planned",
        "label": "Sant Martí — Lithica (Mallorca-Menorca, proyecto)",
        "scope": "insular",
        "countries": ["ES", "ES"],
        "ends": [
            {"name": "Sant Marti", "country": "ES", "region": "baleares"},
            {"name": "Lithica", "country": "ES", "region": "baleares"},
        ],
        "voltage_kv": 132, "kind": "AC, proyecto (no construido)", "status": "proyecto en consulta pública (feb-2026)",
        "note": "Segunda interconexión Mallorca-Menorca, entre una subestación nueva en Alcúdia (Sant Martí "
                "132kV) y otra nueva en Ciutadella (Lithica 132kV) -- distinta de la subestación de Ciutadella "
                "ya en servicio (entrada anterior). En fase de consulta pública desde feb-2026, todavía sin "
                "construir; si 'Lithica' no aparece localizada en OSM es exactamente por eso, no por un fallo "
                "de búsqueda.",
        "source_url": "https://www.ree.es/en/press-office/news/press-release/2026/02/the-new-electricity-link-between-mallorca-and-menorca-enters-public-consultation-phase",
    },
    {
        "id": "algeciras-ceuta",
        "label": "Algeciras — Virgen de África (Ceuta)",
        "scope": "peninsula-ceuta",
        "countries": ["ES", "ES"],
        "ends": [
            {"name": "Algeciras", "country": "ES", "region": "border"},
            {"name": "Virgen de Africa", "country": "ES", "region": "border"},
        ],
        "voltage_kv": 132, "kind": "AC submarino+subterráneo, doble circuito", "status": "en servicio (energizado 10-ago-2026)",
        "note": "68,9km (San Roque, Cádiz -- Ceuta); primera subestación de la red de transporte en Ceuta "
                "(antes dependía solo de su central diésel). Intercambio comercial previsto desde 1-nov-2026. "
                "Un apagón en Ceuta en oct-2026 se originó por una avería en la subestación de Algeciras, "
                "confirmando que el enlace ya transmite oscilaciones de red real. El extremo de 'Algeciras' "
                "en OSM es la subestación general del complejo (hay una más antigua de 220kV en el mismo "
                "entorno); el parque específico de 132kV para esta interconexión no aparece etiquetado por "
                "separado. 'Virgen de África' (Ceuta) no se localizó en OSM -- subestación demasiado nueva "
                "(terminada nov-2025).",
        "source_url": "https://www.ree.es/sites/default/files/2025-11/111125_NP_Primera_subestacion_Ceuta_Peninsulaf.pdf",
    },
    {
        "id": "lanzarote-fuerteventura",
        "label": "Playa Blanca — La Oliva (Lanzarote-Fuerteventura)",
        "scope": "insular",
        "countries": ["ES", "ES"],
        "ends": [
            {"name": "Playa Blanca", "country": "ES", "region": "canarias"},
            {"name": "La Oliva", "country": "ES", "region": "canarias"},
        ],
        "voltage_kv": 132, "kind": "AC subterráneo-submarino, circuito simple", "status": "en servicio (desde 2022)",
        "note": "Además de este enlace de 132kV (terminado 2022), existe un cable de 66kV en servicio desde "
                "2005 (14,5km) entre las mismas islas -- no se dibuja aparte, ambos conectan el mismo par de "
                "islas.",
        "source_url": "https://www.ree.es/en/press-office/news/press-release/2022/10/red-electrica-has-successfully-completed-the-132-kv",
    },
    {
        "id": "tenerife-lagomera",
        "label": "Chío — El Palmar (Tenerife-La Gomera)",
        "scope": "insular",
        "countries": ["ES", "ES"],
        "ends": [
            {"name": "Chio", "country": "ES", "region": "canarias"},
            {"name": "El Palmar", "country": "ES", "region": "canarias"},
        ],
        "voltage_kv": 66, "kind": "AC subterráneo-submarino, doble circuito", "status": "tendido concluido (feb-2026), puesta en servicio no confirmada",
        "note": "36km (subterráneo-submarino). Subestaciones nuevas de 66kV en Chío (Tenerife, en servicio "
                "desde ppios. 2025) y El Palmar (La Gomera, obra terminada jul-2025). REE dio por concluido "
                "el tendido submarino el 5-feb-2026; no se encontró una fuente posterior confirmando la "
                "puesta en servicio comercial del enlace completo (una nota de ago-2025 preveía fin de "
                "2025).",
        "source_url": "https://www.ree.es/en/press-office/news/press-release/2026/02/red-electrica-completes-underwater-electrical-interconnection-between-islands-tenerife-la-gomera",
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
NAME_PREFIXES = sorted([
    "subestacion electrica de ", "subestacion de ", "subestacio de ",
    "subestacion ", "subestacio ",
    "subestacao da central hidroelectrica do ", "subestacao do ", "subestacao da ", "subestacao ",
    "estacio transformadora de ", "estacio transmissora de ",
    "poste electrique de ", "poste source de ", "station de conversion de ",
    "posto de corte do ", "posto de corte de ", "converter hvdc de ", "converter de ",
    "set ",
], key=len, reverse=True)  # longest/most-specific first -- see core_name


def core_name(raw: str) -> str:
    # Each pass strips at most ONE prefix, trying longest-first, then
    # restarts from the top -- NOT "try every prefix against whatever's
    # left after the last one," which could strip a bare prefix like
    # "subestacion " before the longer, more specific "subestacion de "
    # ever gets a chance, leaving a stray "de " stuck to the front (e.g.
    # "subestacion de guillena" -> wrongly "de guillena" instead of
    # "guillena"). Confirmed necessary once bare prefixes (no trailing
    # "de"/"do"/"da") were added for names like "Subestación Formentera"
    # and "Subestación Sant Martí" (no "de" in either).
    n = normalize(raw)
    changed = True
    while changed:
        changed = False
        for prefix in NAME_PREFIXES:
            if n.startswith(prefix):
                n = n[len(prefix):].strip()
                changed = True
                break
    return n.strip()


def _fetch_region(region: str) -> list[dict]:
    cache_path = RAW_DIR / f"substations_{region}.json"
    if cache_path.exists():
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    else:
        bbox = REGIONS[region]
        query = SUBSTATIONS_QUERY.format(south=bbox[0], west=bbox[1], north=bbox[2], east=bbox[3])
        data = None
        for attempt in range(3):
            r = httpx.post(OVERPASS_URL, data={"data": query}, headers=HEADERS, timeout=200)
            if r.status_code == 200:
                RAW_DIR.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(r.text, encoding="utf-8")
                data = r.json()
                break
            print(f"[{region}] attempt {attempt + 1} failed: HTTP {r.status_code}. Backing off...")
            time.sleep(15 * (attempt + 1))
        if data is None:
            raise RuntimeError(f"Overpass query failed after 3 attempts for region '{region}'")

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
    print(f"[{region}] {len(substations)} substations.")
    return substations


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
    # Cross-region collisions (two different real places sharing a short
    # name, e.g. "Sant Martí") are excluded before this ever runs -- see
    # the note above REGIONS -- so this tiebreak only ever has to pick
    # among genuinely same-place candidates.
    candidates.sort(key=lambda s: len(s["tags"]["name"]))
    return candidates[0]


def geocode_place(query: str) -> tuple[float, float] | None:
    cache_path = RAW_DIR / ("nominatim_" + query.split(",")[0].strip().lower().replace(" ", "_") + ".json")
    if cache_path.exists():
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        return (cached["lat"], cached["lon"]) if cached else None

    with httpx.Client(headers=HEADERS, timeout=30) as client:
        r = client.get(NOMINATIM_URL, params={"q": query, "format": "jsonv2", "limit": 1})
        r.raise_for_status()
        results = r.json()
    time.sleep(1.1)  # Nominatim usage policy: max ~1 req/s

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if not results:
        print(f"  WARNING: Nominatim found nothing for {query!r}")
        cache_path.write_text("null", encoding="utf-8")
        return None
    out = {"lat": round(float(results[0]["lat"]), 5), "lon": round(float(results[0]["lon"]), 5)}
    cache_path.write_text(json.dumps(out), encoding="utf-8")
    return (out["lat"], out["lon"])


def fetch() -> list[dict]:
    substations_by_region = {region: _fetch_region(region) for region in REGIONS}

    out = []
    for conn in INTERCONNECTIONS:
        ends_out = []
        for end in conn["ends"]:
            region = end.get("region", "border")
            match = _match_name(end["name"], substations_by_region[region])
            lat, lon, location_source = None, None, None
            if match:
                lat, lon, location_source = match["lat"], match["lon"], "osm_substation"
            else:
                fallback_query = FALLBACK_QUERIES.get((conn["id"], end["name"]))
                if fallback_query:
                    geocoded = geocode_place(fallback_query)
                    if geocoded:
                        lat, lon, location_source = geocoded[0], geocoded[1], "nominatim_place"
            ends_out.append({
                "name": end["name"],
                "country": end["country"],
                "lat": lat,
                "lon": lon,
                "osm_matched": match is not None,
                "osm_id": match["osm_id"] if match else None,
                "location_source": location_source,  # "osm_substation" | "nominatim_place" | null
            })
        both_matched = all(e["osm_matched"] for e in ends_out)
        both_located = all(e["lat"] is not None for e in ends_out)
        if both_matched:
            verified_by = "ree_named + osm_matched"
        elif both_located:
            verified_by = "ree_named + place_geocoded"  # at least one end is a Nominatim place fallback
        else:
            verified_by = "ree_named_only"
        out.append({
            "id": conn["id"],
            "label": conn["label"],
            "scope": conn["scope"],
            "countries": conn["countries"],
            "voltage_kv": conn["voltage_kv"],
            "kind": conn["kind"],
            "status": conn["status"],
            "note": conn["note"],
            "source_url": conn["source_url"],
            "ends": ends_out,
            "verified_by": verified_by,
        })

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    out_path = PROCESSED_DIR / "interconnections.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=None, separators=(",", ":")), encoding="utf-8")
    matched_both = sum(1 for c in out if c["verified_by"] == "ree_named + osm_matched")
    print(f"{out_path.name}: {len(out)} interconnections ({matched_both} with both ends matched in OSM).")
    for c in out:
        def _tag(e):
            if e["osm_matched"]:
                return "OSM"
            if e["location_source"] == "nominatim_place":
                return "geocoded"
            return "no-match"
        names = ", ".join(f"{e['name']}({_tag(e)})" for e in c["ends"])
        print(f"  - {c['label']} [{c['scope']}]: {names}")
    return out


if __name__ == "__main__":
    fetch()
