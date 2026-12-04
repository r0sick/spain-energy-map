"""
Fuzzy-match ESIOS/OMIE Programming Units against Global Energy Monitor's
plant records, to attach real coordinates to up_master.

There is no shared ID between the two sources (confirmed in README) -- UP
codes are market-side identifiers, GEM identifies plants by name. This
script blocks by technology (so solar UPs only ever compare against solar
GEM plants, etc.) and scores name similarity after stripping each source's
own naming conventions (ESIOS's "C.N./C.H./C.C." prefixes, GEM's "power
station/solar farm/..." suffixes).

This is inherently approximate. Matches are kept only above a similarity
threshold and reported with their score -- never silently assumed. Expect
good results for distinctive plants (nuclear, large thermal, named
hydropower) and a much lower hit rate for small solar/wind UPs, which are
frequently named with internal codes (e.g. "AIBER PV02") that don't
resemble GEM's human-readable plant names at all.
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
from rapidfuzz import fuzz, process
from unidecode import unidecode

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"

# up_master.technology_group -> gem_spain.technology_category
GROUP_TO_GEM_TYPE = {
    "Solar": "utility-scale solar",
    "Eólica": "wind",
    "Hidráulica": "hydropower",
    "Gas / Ciclo Combinado": "oil/gas",
    "Nuclear": "nuclear",
    "Carbón y derivados": "coal",
    "Cogeneración / Biomasa / Residuos": "bioenergy",
}

UP_PREFIX_RE = re.compile(
    r"^\s*(C\.?\s*C\.?|C\.?\s*H\.?|C\.?\s*N\.?|C\.?\s*T\.?|U\.?P\.?\s*S\.?F\.?|UOF|UP|EOL|PE|FV|PS)\s*[:.\-]?\s*",
    re.IGNORECASE,
)
GEM_SUFFIX_RE = re.compile(
    r"\s*(nuclear power plant|hydroelectric plant|hydropower plant|power station|"
    r"power plant|solar farm|solar project|wind farm|wind project)\s*$",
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
    # Some names stack prefixes (e.g. "UP PE ANDELLA") -- strip repeatedly
    # until nothing more matches, not just once.
    while True:
        stripped = UP_PREFIX_RE.sub("", name_long)
        if stripped == name_long:
            break
        name_long = stripped
    return _clean(name_long)


def normalize_gem(plant_name: str, unit_name) -> str:
    # GEM keeps the unit number separate from the plant name (e.g. "Almaraz
    # nuclear power plant" + unit "1") where ESIOS bakes it into one string
    # ("C.N. ALMARAZ 1") -- strip the plant-name suffix first, *then* append
    # the unit so "ALMARAZ 1" lines up on both sides.
    core = GEM_SUFFIX_RE.sub("", str(plant_name or ""))
    unit = "" if pd.isna(unit_name) else str(unit_name).strip()
    if unit and unit != "--":
        core = f"{core} {unit}"
    return _clean(core)


SCORE_THRESHOLD = 82
MIN_CAPACITY_RATIO = 0.4  # reject name matches whose MW differ by more than ~2.5x


def capacity_plausible(up_mw: float, gem_mw: float) -> bool:
    if pd.isna(up_mw) or pd.isna(gem_mw) or up_mw <= 0 or gem_mw <= 0:
        return True  # nothing to check against -- don't reject on missing data
    return min(up_mw, gem_mw) / max(up_mw, gem_mw) >= MIN_CAPACITY_RATIO


def crossmatch() -> pd.DataFrame:
    up = pd.read_csv(PROCESSED_DIR / "up_master.csv")
    gem = pd.read_csv(PROCESSED_DIR / "gem_spain.csv")
    gem = gem[gem["status"] == "operating"].copy()

    up["_norm"] = up["name_long"].apply(normalize_up)
    gem["_norm"] = gem.apply(lambda r: normalize_gem(r["plant_name"], r["unit_name"]), axis=1)

    results = []
    for group, gem_type in GROUP_TO_GEM_TYPE.items():
        up_block = up[up["technology_group"] == group]
        gem_block = gem[gem["technology_category"] == gem_type]
        if up_block.empty or gem_block.empty:
            continue

        choices = gem_block["_norm"].tolist()
        for _, up_row in up_block.iterrows():
            if not up_row["_norm"]:
                continue
            match = process.extractOne(up_row["_norm"], choices, scorer=fuzz.token_sort_ratio)
            if match is None or match[1] < SCORE_THRESHOLD:
                continue
            gem_row = gem_block.iloc[match[2]]
            if not capacity_plausible(up_row["mw_max"], gem_row["mw"]):
                continue
            results.append({
                "up_code": up_row["up_code"],
                "up_name": up_row["name_long"],
                "gem_plant_name": gem_row["plant_name"],
                "gem_unit_name": gem_row["unit_name"],
                "lat": gem_row["lat"],
                "lon": gem_row["lon"],
                "location_accuracy": gem_row["location_accuracy"],
                "match_score": match[1],
                "up_mw": up_row["mw_max"],
                "gem_mw": gem_row["mw"],
            })

    df = pd.DataFrame(results)
    out_path = PROCESSED_DIR / "gem_up_crossmatch.csv"
    df.to_csv(out_path, index=False, encoding="utf-8")

    total_up = (up["technology_group"].isin(GROUP_TO_GEM_TYPE)).sum()
    print(f"Matched {len(df)}/{total_up} generation UPs (threshold={SCORE_THRESHOLD}).")
    matched_groups = up.set_index("up_code").loc[df["up_code"], "technology_group"].values
    stats = df.assign(technology_group=matched_groups).groupby("technology_group")["match_score"].agg(["count", "mean"])
    totals = up[up["technology_group"].isin(GROUP_TO_GEM_TYPE)].groupby("technology_group").size()
    stats["total_up"] = totals
    stats["match_rate"] = (stats["count"] / stats["total_up"] * 100).round(1)
    print(stats)
    return df


if __name__ == "__main__":
    crossmatch()
