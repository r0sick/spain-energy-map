"""
Day x hour curtailment heatmap data, by technology group -- same I90DIA03
source as build_curtailment_history.py, but keeping the quarter-hour
dimension instead of collapsing it to a single period total.

build_curtailment_history.py's _parse_one_day (reused by fetch_curtailment_
by_agent.py) melts the 96 quarter-hour columns but then drops that column
from its return value -- fine for a monthly total, useless for a heatmap.
This script re-parses the same cached raw CSVs (data/raw/i90dia/) with its
own parser that keeps quarter_of_day, converts it to an hour-of-day
(0-23), and aggregates by (day-of-month, hour, technology_group) instead
of by up_code/agent_name.

Prototype only: this produces data/processed/curtailment_heatmap.json but
is NOT wired into either dashboard page yet (see map/heatmap_prototype.html,
also standalone). Needs ESIOS_API_KEY in .env only for months not already
cached under data/raw/i90dia/.

Usage:
    python scripts/build_curtailment_heatmap.py --year 2026
    python scripts/build_curtailment_heatmap.py --year 2026 --month 7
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

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"
RAW_DIR = ROOT / "data" / "raw" / "i90dia"
I90DIA_ARCHIVE_ID = 34
I90DIA03_PREFIX = "I90DIA03"
QUARTER_HOURS = 96
HOURS_PER_QUARTER = 0.25
SETTLEMENT_LAG_SAFETY_DAYS = 95  # same margin as build_curtailment_history.py

COLUMN_MAP = {
    "Sentido": "sentido",
    "Unidad de Programación": "up_code",
}


def _parse_one_day_hourly(path: Path) -> pd.DataFrame:
    """Like fetch_curtailment_by_agent._parse_one_day, but keeps hour-of-day
    instead of discarding it. Same dual-encoding handling (ESIOS switched
    I90DIA03's CSV encoding mid-2026 -- see that script's comment)."""
    df = None
    for encoding in ("latin-1", "utf-8-sig"):
        candidate = pd.read_csv(path, sep=";", header=2, encoding=encoding, decimal=",")
        candidate = candidate.rename(columns=COLUMN_MAP)
        if "up_code" in candidate.columns:
            df = candidate
            break
    if df is None:
        raise ValueError(f"{path}: could not find 'Unidad de Programación' column under latin-1 or utf-8-sig")

    quarter_cols = [str(i) for i in range(1, QUARTER_HOURS + 1) if str(i) in df.columns]
    long = df.melt(
        id_vars=["sentido", "up_code"],
        value_vars=quarter_cols,
        var_name="quarter_of_day",
        value_name="mw",
    )
    long = long.dropna(subset=["mw"])
    long["mwh"] = long["mw"] * HOURS_PER_QUARTER
    # Quarter 1-96 of the day -> hour 0-23 (4 quarters per hour).
    long["hour"] = (long["quarter_of_day"].astype(int) - 1) // 4
    day = path.stem.replace(I90DIA03_PREFIX + "_", "")
    long["day"] = pd.to_datetime(day, format="%Y%m%d").day
    return long[["day", "hour", "up_code", "sentido", "mwh"]]


def fetch_month_resilient(start: dt.date, end: dt.date) -> tuple[pd.DataFrame, int, int]:
    """Day-by-day fetch, reusing the local cache under data/raw/i90dia/ when
    present (every day already pulled by build_curtailment_history.py's
    past runs counts here too) and only hitting ESIOS for days missing from
    it. Skips, not crashes on, any single day that fails -- same resilience
    reasoning as build_curtailment_history.py."""
    client = ESIOSClient()
    frames = []
    days_ok = days_failed = 0
    day = start
    while day <= end:
        cached = RAW_DIR / f"I90DIA_{day:%Y%m%d}" / f"{I90DIA03_PREFIX}_{day:%Y%m%d}.csv"
        try:
            if cached.exists():
                day_file = cached
            else:
                files = client.archives.download(I90DIA_ARCHIVE_ID, date=str(day), output_dir=str(RAW_DIR))
                day_file = next(f for f in files if f.name.startswith(I90DIA03_PREFIX))
            frames.append(_parse_one_day_hourly(day_file))
            days_ok += 1
        except Exception as exc:
            print(f"    skipped day {day}: {exc}")
            days_failed += 1
        day += dt.timedelta(days=1)
    long_df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    return long_df, days_ok, days_failed


def safe_months(year: int, month: int | None) -> list[tuple[int, int, dt.date, dt.date]]:
    today = dt.date.today()
    cutoff = today - dt.timedelta(days=SETTLEMENT_LAG_SAFETY_DAYS)
    months = []
    for m in ([month] if month else range(1, 13)):
        start = dt.date(year, m, 1)
        if start > today:
            break
        end = dt.date(year, m, calendar.monthrange(year, m)[1])
        if end > cutoff:
            continue  # too recent -- I90DIA not safely published yet
        months.append((year, m, start, end))
    return months


def build_month(long_df: pd.DataFrame, days_in_month: int) -> dict:
    """Aggregate to a day x hour matrix per technology_group, plus a
    "Todas" rollup across all technologies. unmatched up_codes (not in
    up_master.csv) are excluded, not guessed at -- same stance as
    fetch_curtailment_by_agent.join_to_agents."""
    curtailed = long_df[long_df["sentido"] == "Bajar"].copy()
    curtailed["mwh"] = curtailed["mwh"].abs()

    master = pd.read_csv(PROCESSED_DIR / "up_master.csv")
    # Restrict to generation UPs, same as fetch_curtailment_by_agent.join_to_agents --
    # "Bajar" on a non-generation UP (pumping consumption, demand, storage, cross-
    # border balancing) is a real instruction but isn't "curtailed generation".
    #
    # This totals noticeably higher than curtailment_history.json's monthly figures
    # (e.g. ~489 GWh vs. ~34 GWh for 2026-01) -- that is NOT this script double-
    # counting. curtailment_history.json's total comes from attribute_to_plants(),
    # which inner-joins to power_plants_up_crossmatch.csv: only 205 of 2,972
    # Generación UPs have ever been matched to a geolocated plant there, so that
    # figure is deliberately a small verified-location subset, not the national
    # total. This script joins to technology_group only (every Generación UP has
    # one, confirmed: 2972/2972) and so reflects true national curtailment by
    # technology -- a different, broader population than the rest of the
    # dashboard, by design, not a discrepancy to reconcile.
    master = master[master["up_type"] == "Generación"][["up_code", "technology_group"]]
    unmatched = set(curtailed["up_code"]) - set(master["up_code"])
    if unmatched:
        print(f"    note: {len(unmatched)} curtailed UP code(s) not found in up_master -- excluded, not guessed")

    joined = curtailed.merge(master, how="inner", on="up_code")
    technologies = sorted(joined["technology_group"].dropna().unique().tolist())

    def matrix_for(subset: pd.DataFrame) -> list[list[float]]:
        grid = [[0.0] * 24 for _ in range(days_in_month)]
        totals = subset.groupby(["day", "hour"])["mwh"].sum()
        for (day, hour), mwh in totals.items():
            grid[day - 1][hour] = round(float(mwh), 2)
        return grid

    matrices = {"Todas": matrix_for(joined)}
    for tech in technologies:
        matrices[tech] = matrix_for(joined[joined["technology_group"] == tech])

    return {
        "technologies": ["Todas"] + technologies,
        "matrix": matrices,
        "curtailed_mwh_total": round(float(joined["mwh"].sum()), 2),
    }


def build(year: int, month: int | None) -> list[dict]:
    months = safe_months(year, month)
    if not months:
        print(f"No months of {year} are safely past the ~90-day I90DIA settlement lag yet.")
        return []

    history = []
    for y, m, start, end in months:
        label = f"{y}-{m:02d}"
        days_in_month = calendar.monthrange(y, m)[1]
        print(f"Building heatmap for {label} ({start} .. {end})...")
        long_df, days_ok, days_failed = fetch_month_resilient(start, end)
        if days_ok == 0:
            print(f"  skipped {label}: 0 of {days_ok + days_failed} days available")
            continue
        if days_failed:
            print(f"  note: {days_failed} day(s) in {label} failed/missing and were excluded")
        month_data = build_month(long_df, days_in_month)
        history.append({
            "year_month": label,
            "period_start": str(start),
            "period_end": str(end),
            "days_in_month": days_in_month,
            "days_ok": days_ok,
            "days_failed": days_failed,
            **month_data,
        })
        print(f"  {label}: {month_data['curtailed_mwh_total']:.1f} MWh curtailed total "
              f"({days_ok} day(s) ok, {days_failed} failed), {len(month_data['technologies'])} technology group(s)")

    out_path = PROCESSED_DIR / "curtailment_heatmap.json"
    out_path.write_text(json.dumps(history, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"{out_path.name}: {len(history)} month(s).")
    return history


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--year", type=int, default=dt.date.today().year)
    parser.add_argument("--month", type=int, default=None, help="1-12; omit for the whole year")
    args = parser.parse_args()
    build(args.year, args.month)
