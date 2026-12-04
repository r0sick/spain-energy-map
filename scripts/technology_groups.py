"""
Collapse ESIOS's 43 raw "Tipo de producción" values into a small, fixed set
of technology groups for charting (8 identity colors + "Otros" catch-all --
see dataviz skill: categorical palettes don't scale past 8 series).
"""

from __future__ import annotations

# Order matters: this is the fixed slot order charts assign colors in.
GROUPS: dict[str, list[str]] = {
    "Solar": ["Solar fotovoltaica", "Solar térmica"],
    "Eólica": ["Eólica terrestre", "Eólica marina"],
    "Hidráulica": ["Hidráulica UGH", "Hidráulica no UGH", "Turbinación bombeo"],
    "Gas / Ciclo Combinado": ["Ciclo Combinado", "Gas Natural"],
    "Nuclear": ["Nuclear"],
    "Carbón y derivados": [
        "Hulla antracita",
        "Hulla sub-bituminosa",
        "Derivados del petróleo ó carbón",
        "Fuel",
    ],
    "Cogeneración / Biomasa / Residuos": [
        "Gas Natural Cogeneración",
        "Biomasa",
        "Biogás",
        "Residuos varios",
        "Residuos domésticos y similares",
        "Energía residual",
    ],
    "Almacenamiento / Híbridas": [
        "Almacenamiento",
        "Híbrida renovable",
        "Híbrida renovable-almacenamiento",
        "Híbrida renovable-térmica no renovable",
        "Hibrida renovable-térmica no renovable-almacenamiento",
    ],
}

_LOOKUP = {raw: group for group, raws in GROUPS.items() for raw in raws}


def to_group(raw_technology: str) -> str:
    return _LOOKUP.get(raw_technology, "Otros")


GROUP_ORDER = list(GROUPS.keys()) + ["Otros"]
