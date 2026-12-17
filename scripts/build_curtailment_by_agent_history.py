"""
Month-by-month curtailment-by-agent history, plus a combined total: for
every FULL calendar month safely past ESIOS I90DIA's ~90-day settlement
lag, fetch it (reusing data/raw/i90dia cache when present) and summarize
curtailed MWh and intensity per market agent -- same join as
fetch_curtailment_by_agent.py, run once per month instead of once for a
single ad-hoc date range.

The "total" entry is NOT the sum of each month's intensity_pct (that
wouldn't be meaningful -- intensity is already a ratio). It's recomputed
from the concatenated curtailment rows across all included months, with
the capacity-hours denominator using the total days actually fetched, so
it's the exact figure you'd get from fetching the whole span in one go.

A month only appears here if calendar.monthrange's last day is already
safely past the settlement lag -- see safe_months() in
build_curtailment_history.py (reused here, not redefined, so "what counts
as a safe month" can't drift between this and the per-node history). A
month can still have days_failed > 0 inside it (a single ESIOS hiccup),
in which case it's used as-is with the actual days_ok, not excluded
outright -- same convention as build_curtailment_history.py.

Needs ESIOS_API_KEY in .env, except for months already cached under
data/raw/i90dia/ from an earlier run (no network calls then).

Usage:
    python scripts/build_curtailment_by_agent_history.py --year 2026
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

from build_curtailment_history import fetch_month_resilient, safe_months  # noqa: E402
from fetch_curtailment_by_agent import curtail_join, summarize_agents  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"


def build(year: int) -> dict | None:
    months = safe_months(year)
    if not months:
        print(f"No months of {year} are safely past the ~90-day I90DIA settlement lag yet.")
        return None

    history = []
    joined_frames = []
    master = None
    total_days_ok = 0

    for y, m, start, end in months:
        label = f"{y}-{m:02d}"
        print(f"Fetching {label} ({start} .. {end})...")
        long_df, days_ok, days_failed = fetch_month_resilient(start, end)
        if days_ok == 0:
            print(f"  skipped {label}: 0 of {days_ok + days_failed} days fetched successfully")
            continue
        if days_failed:
            print(f"  note: {days_failed} day(s) in {label} failed and were excluded, not guessed at")

        joined, master = curtail_join(long_df)
        per_agent = summarize_agents(joined, master, period_hours=days_ok * 24)
        days_in_month = calendar.monthrange(y, m)[1]
        history.append({
            "year_month": label,
            "period_start": str(start),
            "period_end": str(end),
            "days_in_month": days_in_month,
            "days_ok": days_ok,
            "days_failed": days_failed,
            "agents": per_agent.to_dict(orient="records"),
        })
        joined_frames.append(joined)
        total_days_ok += days_ok
        print(f"  {label}: {len(per_agent)} agents, {per_agent['curtailed_mwh'].sum():.1f} MWh curtailed total "
              f"({days_ok}/{days_in_month} days)")

    if not history:
        print("No month had any usable data -- nothing written.")
        return None

    all_joined = pd.concat(joined_frames, ignore_index=True)
    total_per_agent = summarize_agents(all_joined, master, period_hours=total_days_ok * 24)
    total = {
        "period_start": history[0]["period_start"],
        "period_end": history[-1]["period_end"],
        "months_included": len(history),
        "days_ok": total_days_ok,
        "agents": total_per_agent.to_dict(orient="records"),
    }

    payload = {"months": history, "total": total}
    out_path = PROCESSED_DIR / "curtailment_by_agent_history.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{out_path.name}: {len(history)} month(s) + 1 total, {len(total_per_agent)} agents overall.")
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--year", type=int, default=dt.date.today().year)
    args = parser.parse_args()
    build(args.year)
