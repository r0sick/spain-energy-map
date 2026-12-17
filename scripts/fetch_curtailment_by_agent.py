"""
Part 2: fetch curtailment data broken down by individual UP (ESIOS I90DIA,
archive 34, sheet/table I90DIA03), then join to up_master.csv's up_code to
attribute curtailed energy to market agents.

Unlike the GEM<->UP cross-match (fuzzy name matching, low hit rates), this
join is EXACT: I90DIA03 already keys rows by "Unidad de Programacion", the
same UP codes OMIE/ESIOS use everywhere else in this pipeline. Spot-checked
at 96% overlap against up_master.csv for a sample day.

I90DIA is published ~90 days after the fact (final settlement) -- whatever
date range you fetch, treat it as "what happened ~3 months ago", not a
live figure. It also comes back as ~40 separate per-day CSVs (I90DIA00..42,
one per report table); only I90DIA03 (technical-restriction redispatch by
UP) is used here.

"Curtailment" = rows where Sentido == "Bajar" (the UP was instructed to
REDUCE output for technical-restriction reasons). Sentido == "Subir" rows
(instructed to increase) are fetched too and kept separate -- that's a
different story (called on for extra output), not curtailment.

Each quarter-hour column holds an average-MW setpoint for that 15-minute
interval; multiplying by 0.25h converts it to MWh for energy totals.

The "% curtailed" figure here is a PROXY -- curtailed MWh as a percentage
of the UP's installed-capacity-hours for the period (mw_max * period
hours), not of its actual delivered output. True "% of actual output"
would need a separate real-generation dataset (e.g. P48 schedules), which
this script does not fetch. Said proxy is "curtailment intensity", not
literal output share, and is labelled as such in the output.

Needs ESIOS_API_KEY in .env (see README). Usage:
    python scripts/fetch_curtailment_by_agent.py --start 2026-09-01 --end 2026-09-07
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

load_dotenv()

from esios import ESIOSClient  # noqa: E402  (after load_dotenv)

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"
I90DIA_ARCHIVE_ID = 34
I90DIA03_PREFIX = "I90DIA03"
QUARTER_HOURS = 96
HOURS_PER_QUARTER = 0.25

COLUMN_MAP = {
    "Redespacho": "redespacho",
    "Sentido": "sentido",
    "Unidad de Programación": "up_code",
    "Tipo Oferta": "tipo_oferta",
    "Tipo cálculo": "tipo_calculo",
    "Tipo Restricción": "restriction_type",
}


def _parse_one_day(path: Path) -> pd.DataFrame:
    # ESIOS has changed this report's file encoding mid-year without notice:
    # files from early 2026 are UTF-8 with a BOM, files from September 2026
    # are plain Latin-1 (confirmed by inspecting the raw bytes of both) --
    # same column layout, different encoding. Try both rather than assume
    # one: a wrong encoding doesn't raise here, it just mangles accented
    # column names (e.g. "Unidad de Programación" -> garbage), so
    # COLUMN_MAP's rename silently matches nothing and up_code goes missing
    # three steps later instead of failing where the real cause is visible.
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
        id_vars=["redespacho", "sentido", "up_code", "restriction_type"],
        value_vars=quarter_cols,
        var_name="quarter_of_day",
        value_name="mw",
    )
    long = long.dropna(subset=["mw"])
    long["mwh"] = long["mw"] * HOURS_PER_QUARTER
    day = path.stem.replace(I90DIA03_PREFIX + "_", "")
    long["date"] = pd.to_datetime(day, format="%Y%m%d").date()
    return long[["date", "up_code", "sentido", "restriction_type", "mwh"]]


def fetch(start: str, end: str) -> pd.DataFrame:
    client = ESIOSClient()
    files = client.archives.download(
        I90DIA_ARCHIVE_ID, start=start, end=end, output_dir=str(ROOT / "data" / "raw" / "i90dia")
    )
    day_files = [f for f in files if f.name.startswith(I90DIA03_PREFIX)]
    if not day_files:
        raise RuntimeError(f"No {I90DIA03_PREFIX} files returned for {start}..{end}")

    frames = [_parse_one_day(f) for f in day_files]
    long = pd.concat(frames, ignore_index=True)

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    long.to_csv(PROCESSED_DIR / "curtailment_by_up.csv", index=False, encoding="utf-8")
    print(f"curtailment_by_up.csv: {len(long)} rows, {long['up_code'].nunique()} UPs, "
          f"{long['date'].nunique()} day(s)")
    return long


def curtail_join(long: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Filter to curtailment rows (Sentido == 'Bajar') and join them to each
    UP's agent/capacity from up_master.csv. Pulled out of join_to_agents so
    build_curtailment_by_agent_history.py can reuse the exact same join per
    month, and again across months for a combined total, instead of
    re-deriving it (and risking it drifting from the single-period script).
    Returns (joined curtailment rows, full Generación master) -- the master
    is returned too since summarize_agents() needs it for installed_mw per
    agent, including agents with zero curtailment that month.
    """
    master = pd.read_csv(PROCESSED_DIR / "up_master.csv")
    master = master[master["up_type"] == "Generación"][["up_code", "agent_name", "mw_max"]]

    curtailed = long[long["sentido"] == "Bajar"].copy()
    # "Bajar" (reduce) rows carry a negative MW delta in the source report --
    # take the magnitude so "curtailed_mwh" reads as a plain positive amount
    # instead of a confusing negative number.
    curtailed["mwh"] = curtailed["mwh"].abs()
    unmatched = set(curtailed["up_code"]) - set(master["up_code"])
    if unmatched:
        print(f"Warning: {len(unmatched)} curtailed UP codes not found in up_master "
              f"(stale registry or non-generation UP) -- excluded, not guessed.")

    joined = curtailed.merge(master, how="inner", on="up_code")
    return joined, master


def summarize_agents(joined: pd.DataFrame, master: pd.DataFrame, period_hours: float) -> pd.DataFrame:
    """Per-agent curtailed MWh and the installed-capacity-hours intensity
    proxy, for whatever period `joined`/`period_hours` cover (one day, one
    month, or many months concatenated for a combined total)."""
    per_agent = joined.groupby("agent_name").agg(
        curtailed_mwh=("mwh", "sum"),
        up_count=("up_code", "nunique"),
    ).reset_index()

    # Installed capacity per agent (all their generation UPs, not just the
    # curtailed ones) -- the denominator for the intensity proxy.
    capacity_per_agent = master.groupby("agent_name")["mw_max"].sum().reset_index()
    capacity_per_agent = capacity_per_agent.rename(columns={"mw_max": "installed_mw"})

    per_agent = per_agent.merge(capacity_per_agent, how="left", on="agent_name")
    per_agent["capacity_mwh_period"] = per_agent["installed_mw"] * period_hours
    per_agent["curtailment_intensity_pct"] = (
        per_agent["curtailed_mwh"] / per_agent["capacity_mwh_period"] * 100
    ).round(2)
    return per_agent.sort_values("curtailment_intensity_pct", ascending=False)


def join_to_agents(long: pd.DataFrame, start: str, end: str) -> pd.DataFrame:
    joined, master = curtail_join(long)
    period_hours = long["date"].nunique() * 24
    per_agent = summarize_agents(joined, master, period_hours)

    out_path = PROCESSED_DIR / "curtailment_by_agent.csv"
    per_agent.to_csv(out_path, index=False, encoding="utf-8")

    # JSON includes the period dates alongside the rows -- the dashboard
    # needs to show *when* this data is from (it's always ~90 days stale),
    # not just the ranking, or it risks looking like a live figure.
    import json
    json_path = PROCESSED_DIR / "curtailment_by_agent.json"
    payload = {
        "period_start": start,
        "period_end": end,
        "agents": per_agent.to_dict(orient="records"),
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"{out_path.name} / {json_path.name}: {len(per_agent)} agents, period={period_hours}h")
    return per_agent


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", required=True, help="YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="YYYY-MM-DD")
    args = parser.parse_args()
    long_df = fetch(args.start, args.end)
    result = join_to_agents(long_df, args.start, args.end)
    print(result.head(15).to_string(index=False))
