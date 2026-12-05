"""
Fuzzy-match ESIOS/OMIE Programming Units against the merged REE+OSM plant
dataset (build_power_plants.py), to attach real coordinates to up_master
and to back the map's curtailment-ring overlay. Replaces
crossmatch_osm_up.py (itself a replacement for crossmatch_gem_up.py) now
that the plant layer is a merge rather than a single source.

Same approach as both predecessors: block by technology_group (a shared
taxonomy across ESIOS/REE/OSM at this point), fuzzy name match via
rapidfuzz, reject if capacities differ by more than ~2.5x. The plant name
cleanup (`_clean`, prefix-stripping) generalizes across both sources since
REE and OSM both use ordinary Spanish plant-naming conventions ("Parque
Eólico X", "Central Hidroeléctrica de Y", etc.).
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
from rapidfuzz import fuzz, process
from unidecode import unidecode

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"

UP_PREFIX_RE = re.compile(
    r"^\s*(C\.?\s*C\.?|C\.?\s*H\.?|C\.?\s*N\.?|C\.?\s*T\.?|U\.?P\.?\s*S\.?F\.?|UOF|UP|EOL|PE|FV|PS)\s*[:.\-]?\s*",
    re.IGNORECASE,
)
PLANT_PREFIX_RE = re.compile(
    r"^(parque e[oó]lico|parque solar( fotovoltaico)?|planta solar( fotovoltaica)?|"
    r"planta fotovoltaica|central (hidroel[eé]ctrica|t[eé]rmica|nuclear)|c\.?\s*h\.?|"
    r"c\.?\s*n\.?|c\.?\s*c\.?|p\.?\s*e\.?|p\.?\s*s\.?f\.?v\.?|i\.?f\.?)\s*(de\s+|del\s+)?",
    re.IGNORECASE,
)
ROMAN_MAP = {" I": " 1", " II": " 2", " III": " 3", " IV": " 4", " V": " 5"}


def _clean(name: str) -> str:
    name = unidecode(name).upper()
    for roman, digit in ROMAN_MAP.items():
        if name.endswith(roman):
            name = name[: -len(roman)] + digit
    name = re.sub(r"[^A-Z0-9 ]", " ", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name


def normalize_up(name_long: str) -> str:
    name_long = "" if pd.isna(name_long) else str(name_long)
    while True:
        stripped = UP_PREFIX_RE.sub("", name_long)
        if stripped == name_long:
            break
        name_long = stripped
    return _clean(name_long)


def normalize_plant(name: str) -> str:
    name = "" if pd.isna(name) else str(name)
    while True:
        stripped = PLANT_PREFIX_RE.sub("", name)
        if stripped == name:
            break
        name = stripped
    return _clean(name)


SCORE_THRESHOLD = 82
MIN_CAPACITY_RATIO = 0.4


def capacity_plausible(up_mw: float, plant_mw: float) -> bool:
    if pd.isna(up_mw) or pd.isna(plant_mw) or up_mw <= 0 or plant_mw <= 0:
        return True
    return min(up_mw, plant_mw) / max(up_mw, plant_mw) >= MIN_CAPACITY_RATIO


def crossmatch() -> pd.DataFrame:
    up = pd.read_csv(PROCESSED_DIR / "up_master.csv")
    plants = pd.read_csv(PROCESSED_DIR / "power_plants.csv")
    plants = plants[plants["name"].notna()].copy()

    up["_norm"] = up["name_long"].apply(normalize_up)
    plants["_norm"] = plants["name"].apply(normalize_plant)

    results = []
    for group in up["technology_group"].unique():
        up_block = up[up["technology_group"] == group]
        plant_block = plants[plants["technology_group"] == group]
        if up_block.empty or plant_block.empty:
            continue

        choices = plant_block["_norm"].tolist()
        for _, up_row in up_block.iterrows():
            if not up_row["_norm"]:
                continue
            match = process.extractOne(up_row["_norm"], choices, scorer=fuzz.token_sort_ratio)
            if match is None or match[1] < SCORE_THRESHOLD:
                continue
            plant_row = plant_block.iloc[match[2]]
            if not capacity_plausible(up_row["mw_max"], plant_row["mw"]):
                continue
            results.append({
                "up_code": up_row["up_code"],
                "up_name": up_row["name_long"],
                "plant_id": plant_row["plant_id"],
                "plant_name": plant_row["name"],
                "plant_source": plant_row["source"],
                "lat": plant_row["lat"],
                "lon": plant_row["lon"],
                "match_score": match[1],
                "up_mw": up_row["mw_max"],
                "plant_mw": plant_row["mw"],
            })

    df = pd.DataFrame(results)
    out_path = PROCESSED_DIR / "power_plants_up_crossmatch.csv"
    df.to_csv(out_path, index=False, encoding="utf-8")

    attempted_groups = plants["technology_group"].unique()
    totals = up[up["technology_group"].isin(attempted_groups)].groupby("technology_group").size()
    total_up = int(totals.sum())
    print(f"Matched {len(df)}/{total_up} generation UPs (threshold={SCORE_THRESHOLD}).")

    counts = df["up_code"].map(up.set_index("up_code")["technology_group"]).value_counts() if len(df) else pd.Series(dtype=int)
    stats = pd.DataFrame({"total_up": totals})
    stats["count"] = counts.reindex(stats.index).fillna(0).astype(int)
    stats["match_rate"] = (stats["count"] / stats["total_up"] * 100).round(1)
    print(stats)
    return df


if __name__ == "__main__":
    crossmatch()
