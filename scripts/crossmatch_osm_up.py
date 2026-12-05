"""
Fuzzy-match ESIOS/OMIE Programming Units against OSM's power=plant records,
to attach real coordinates to up_master -- replacing crossmatch_gem_up.py as
the map's plant-location source (see fetch_osm_power_plants.py's docstring
for why). Same rationale as that script: no shared ID between the two
sources, so this blocks by technology_group (now a shared taxonomy on both
sides, since fetch_osm_power_plants.py already maps OSM's plant:source into
it) and scores name similarity after stripping each source's own naming
conventions.

Same caveats as the GEM version: approximate, kept only above a similarity
threshold, reported with match rate by technology -- never silently assumed.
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


SCORE_THRESHOLD = 82
MIN_CAPACITY_RATIO = 0.4  # reject name matches whose MW differ by more than ~2.5x


def capacity_plausible(up_mw: float, osm_mw: float) -> bool:
    if pd.isna(up_mw) or pd.isna(osm_mw) or up_mw <= 0 or osm_mw <= 0:
        return True
    return min(up_mw, osm_mw) / max(up_mw, osm_mw) >= MIN_CAPACITY_RATIO


def crossmatch() -> pd.DataFrame:
    up = pd.read_csv(PROCESSED_DIR / "up_master.csv")
    osm = pd.read_csv(PROCESSED_DIR / "osm_power_plants.csv")
    osm = osm[osm["name_clean"].notna()].copy()

    up["_norm"] = up["name_long"].apply(normalize_up)
    osm["_norm"] = osm["name_clean"].apply(_clean)

    results = []
    for group in up["technology_group"].unique():
        up_block = up[up["technology_group"] == group]
        osm_block = osm[osm["technology_group"] == group]
        if up_block.empty or osm_block.empty:
            continue

        choices = osm_block["_norm"].tolist()
        for _, up_row in up_block.iterrows():
            if not up_row["_norm"]:
                continue
            match = process.extractOne(up_row["_norm"], choices, scorer=fuzz.token_sort_ratio)
            if match is None or match[1] < SCORE_THRESHOLD:
                continue
            osm_row = osm_block.iloc[match[2]]
            if not capacity_plausible(up_row["mw_max"], osm_row["mw"]):
                continue
            results.append({
                "up_code": up_row["up_code"],
                "up_name": up_row["name_long"],
                "osm_id": osm_row["osm_id"],
                "osm_name": osm_row["name"],
                "lat": osm_row["lat"],
                "lon": osm_row["lon"],
                "match_score": match[1],
                "up_mw": up_row["mw_max"],
                "osm_mw": osm_row["mw"],
            })

    df = pd.DataFrame(results)
    out_path = PROCESSED_DIR / "osm_up_crossmatch.csv"
    df.to_csv(out_path, index=False, encoding="utf-8")

    attempted_groups = osm["technology_group"].unique()
    totals = up[up["technology_group"].isin(attempted_groups)].groupby("technology_group").size()
    total_up = int(totals.sum())
    print(f"Matched {len(df)}/{total_up} generation UPs (threshold={SCORE_THRESHOLD}).")

    counts = df["up_code"].map(up.set_index("up_code")["technology_group"]).value_counts() if len(df) else pd.Series(dtype=int)
    stats = pd.DataFrame({"total_up": totals})
    stats["count"] = counts.reindex(stats.index).fillna(0).astype(int)
    stats["mean_score"] = df.assign(
        technology_group=df["up_code"].map(up.set_index("up_code")["technology_group"])
    ).groupby("technology_group")["match_score"].mean().reindex(stats.index) if len(df) else None
    stats["match_rate"] = (stats["count"] / stats["total_up"] * 100).round(1)
    print(stats)
    return df


if __name__ == "__main__":
    crossmatch()
