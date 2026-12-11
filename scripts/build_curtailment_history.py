"""
Month-by-month curtailment history for a whole year: for every FULL
calendar month that is safely past ESIOS I90DIA's ~90-day settlement lag,
fetch it and attribute curtailed MWh to (a) individual plants (same
cross-match join as curtailment_by_plant.py) and (b) their nearest REE
grid-access node (same proximity method the earlier one-off saturation
analysis used -- reusing the precomputed plant_nearest_node.csv rather
than recomputing distances every run, since plant/node locations don't
change month to month. Still a proximity INFERENCE, not verified
electrical topology -- see README).

fetch_curtailment_by_agent.py and curtailment_by_plant.py only ever hold
ONE period at a time (each run overwrites the last). This script is the
batch/history version: it calls the same ESIOS archive (34, I90DIA, table
I90DIA03) once per month, so a full-year run makes ~8-12 separate
downloads and can take several minutes.

A month is skipped, not guessed at, if its last day is within
SETTLEMENT_LAG_SAFETY_DAYS of today (I90DIA for that month 404s/fails to
parse because it isn't published yet -- a real, expected condition, not
an error to chase).

Usage: python scripts/build_curtailment_history.py --year 2026
"""

from __future__ import annotations

import argparse
import calendar
import datetime as dt
import json
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

load_dotenv()

from esios import ESIOSClient  # noqa: E402  (after load_dotenv)
from fetch_curtailment_by_agent import (  # noqa: E402
    I90DIA03_PREFIX,
    I90DIA_ARCHIVE_ID,
    _parse_one_day,
)

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"
RAW_DIR = ROOT / "data" / "raw" / "i90dia"
SETTLEMENT_LAG_SAFETY_DAYS = 95  # ~90-day lag (per README) + a margin


def fetch_month_resilient(start: dt.date, end: dt.date) -> tuple[pd.DataFrame, int, int]:
    """Day-by-day I90DIA fetch, skipping (not crashing on) any single day
    that fails -- confirmed by this exact failure: ESIOS occasionally
    returns a non-zip response for a day that isn't actually published yet
    even past the nominal ~90-day lag (August 2026 broke this way at day
    24), and archives.download()'s own range loop only catches failures at
    the request/configure step, not at zip-extraction, so one bad day
    crashes the whole range instead of being skipped. Fetching day-by-day
    here, with our own try/except per day, avoids that. Already-cached
    days (from an earlier run) are a fast no-network cache hit.

    Also confirmed by direct inspection: ESIOS changed this report's CSV
    encoding mid-2026 (January's files are UTF-8-with-BOM, September's are
    Latin-1) -- handled in fetch_curtailment_by_agent._parse_one_day, not
    here.

    Returns (concatenated long df, days_ok, days_failed).
    """
    client = ESIOSClient()
    frames = []
    days_ok = days_failed = 0
    day = start
    while day <= end:
        try:
            files = client.archives.download(
                I90DIA_ARCHIVE_ID, date=str(day), output_dir=str(RAW_DIR)
            )
            day_file = next(f for f in files if f.name.startswith(I90DIA03_PREFIX))
            frames.append(_parse_one_day(day_file))
            days_ok += 1
        except Exception as exc:
            print(f"    skipped day {day}: {exc}")
            days_failed += 1
        day += dt.timedelta(days=1)
    long_df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    return long_df, days_ok, days_failed


def safe_months(year: int) -> list[tuple[int, int, dt.date, dt.date]]:
    today = dt.date.today()
    cutoff = today - dt.timedelta(days=SETTLEMENT_LAG_SAFETY_DAYS)
    months = []
    for m in range(1, 13):
        start = dt.date(year, m, 1)
        if start > today:
            break
        end = dt.date(year, m, calendar.monthrange(year, m)[1])
        if end > cutoff:
            continue  # too recent -- I90DIA not safely published yet
        months.append((year, m, start, end))
    return months


def attribute_to_plants(long_df: pd.DataFrame, period_days: int) -> pd.DataFrame:
    """Same join as curtailment_by_plant.py's build(), scoped to one month."""
    curtailed = long_df[long_df["sentido"] == "Bajar"].copy()
    curtailed["mwh"] = curtailed["mwh"].abs()
    per_up = curtailed.groupby("up_code")["mwh"].sum().reset_index().rename(columns={"mwh": "curtailed_mwh"})

    crossmatch = pd.read_csv(PROCESSED_DIR / "power_plants_up_crossmatch.csv")[
        ["up_code", "plant_id", "plant_name"]
    ]
    master = pd.read_csv(PROCESSED_DIR / "up_master.csv")[
        ["up_code", "name_long", "agent_name", "technology_group", "mw_max"]
    ]
    plants = per_up.merge(crossmatch, how="inner", on="up_code").merge(master, how="left", on="up_code")
    plants["capacity_mwh_period"] = plants["mw_max"] * period_days * 24
    plants["curtailment_intensity_pct"] = (
        plants["curtailed_mwh"] / plants["capacity_mwh_period"] * 100
    ).round(2)
    return plants


def join_nearest_node(plants: pd.DataFrame) -> pd.DataFrame:
    """Attach each plant's nearest REE grid node (precomputed, proximity-
    based -- NOT verified electrical topology) -- kept as its own step so
    the per-PLANT rows (for drill-down) and the per-NODE rollup both come
    from exactly the same join, instead of two separate ones drifting."""
    nearest = pd.read_csv(PROCESSED_DIR / "plant_nearest_node.csv")[
        ["plant_id", "nearest_node_id", "nearest_node_name", "nearest_node_voltage_kv",
         "nearest_node_matched_osm", "distance_km"]
    ]
    joined = plants.merge(nearest, how="left", on="plant_id")
    joined["weak_assignment"] = joined["distance_km"] > 20
    return joined


def attribute_to_nodes(joined: pd.DataFrame) -> pd.DataFrame:
    """Group plants' curtailed_mwh by nearest REE grid node."""
    grouped = joined.groupby(
        ["nearest_node_id", "nearest_node_name", "nearest_node_voltage_kv", "nearest_node_matched_osm"],
        dropna=False,
    ).agg(
        curtailed_mwh=("curtailed_mwh", "sum"),
        plant_count=("plant_id", "nunique"),
        weak_count=("weak_assignment", "sum"),
        min_distance_km=("distance_km", "min"),
        max_distance_km=("distance_km", "max"),
    ).reset_index()
    return grouped.sort_values("curtailed_mwh", ascending=False)


PLANT_EXPORT_COLUMNS = [
    "plant_id", "name_long", "agent_name", "technology_group", "mw_max",
    "curtailed_mwh", "curtailment_intensity_pct",
    "nearest_node_id", "nearest_node_name", "nearest_node_voltage_kv",
    "distance_km", "weak_assignment",
]


def plants_for_export(joined: pd.DataFrame) -> list[dict]:
    """Per-plant rows for the dashboard's node -> plant drill-down. NaN must
    become a real None before json.dumps: a bare NaN token is valid for
    Python's own reader but not valid JSON, and silently breaks a
    browser's JSON.parse (the exact bug fixed in curtailment_by_plant.py).
    Plain `.where(pd.notnull(df), None)` does NOT do this on a float
    column -- pandas coerces the replacement back to NaN to keep the
    column numeric (confirmed: it's a no-op there). Casting to object
    dtype first is what actually makes None stick instead of a dtype
    putting it back."""
    subset = joined[PLANT_EXPORT_COLUMNS].sort_values("curtailed_mwh", ascending=False)
    subset = subset.astype(object).where(pd.notnull(subset), None)
    return subset.to_dict(orient="records")


def build(year: int) -> list[dict]:
    months = safe_months(year)
    if not months:
        print(f"No months of {year} are safely past the ~90-day I90DIA settlement lag yet.")
        return []

    history = []
    for y, m, start, end in months:
        label = f"{y}-{m:02d}"
        print(f"Fetching {label} ({start} .. {end})...")
        long_df, days_ok, days_failed = fetch_month_resilient(start, end)
        if days_ok == 0:
            print(f"  skipped {label}: 0 of {days_ok + days_failed} days fetched successfully")
            continue
        if days_failed:
            print(f"  note: {days_failed} day(s) in {label} failed and were excluded, not guessed at")
        # Use only the days actually fetched for the capacity-hours denominator
        # (a partial month's curtailment_intensity_pct would otherwise be
        # diluted against calendar days that aren't actually in the data).
        plants = attribute_to_plants(long_df, period_days=days_ok)
        joined = join_nearest_node(plants)
        nodes = attribute_to_nodes(joined)
        history.append({
            "year_month": label,
            "period_start": str(start),
            "period_end": str(end),
            "period_days": days_ok,
            "days_failed": days_failed,
            "plant_count": int(plants["plant_id"].nunique()),
            "curtailed_mwh_total": round(float(plants["curtailed_mwh"].sum()), 2),
            "top_nodes": nodes.head(15).to_dict(orient="records"),
            "plants": plants_for_export(joined),
        })
        print(f"  {label}: {len(plants)} plants, {plants['curtailed_mwh'].sum():.1f} MWh curtailed total "
              f"({days_ok} day(s) ok, {days_failed} failed)")

    out_path = PROCESSED_DIR / "curtailment_history.json"
    out_path.write_text(json.dumps(history, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"{out_path.name}: {len(history)} month(s) of confirmed I90DIA data for {year}.")
    return history


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--year", type=int, default=dt.date.today().year)
    args = parser.parse_args()
    build(args.year)
