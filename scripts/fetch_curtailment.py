"""
Part 2 starter: fetch curtailment / technical-restriction data from ESIOS.

Two sources, same report family, different speed/detail trade-off (see README):
  - I3DIA  (archive 32): published ~3 days after the fact, aggregated BY TECHNOLOGY.
  - I90DIA (archive 34): published ~90 days after (final settlement), broken
    down by individual UP code -- joinable with up_master.csv's up_code.

This script fetches I3DIA (the fast one) for a given date range and extracts
sheet I3DIA03 ("Resultado de la Resolución de Restricciones en el Mercado
Diario") into a clean long-format CSV: one row per technology per
quarter-hour, in MW.

Needs ESIOS_API_KEY in .env (see README). Usage:
    python scripts/fetch_curtailment.py --start 2026-10-01 --end 2026-10-07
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
I3DIA_ARCHIVE_ID = 32
I3DIA03_SHEET = "I3DIA03"


def _melt_one_day(path: Path) -> pd.DataFrame:
    wide = pd.read_excel(path, sheet_name=I3DIA03_SHEET, header=2)
    day = pd.read_excel(path, sheet_name=I3DIA03_SHEET, header=None, nrows=2).iloc[1, 5]
    day = pd.to_datetime(day).date()

    quarter_cols = [c for c in wide.columns if isinstance(c, (int, float))]
    long = wide.melt(
        id_vars=["Redespacho", "Sentido", "Concepto", "Tipo Restricción"],
        value_vars=quarter_cols,
        var_name="quarter_of_day",
        value_name="mw",
    )
    long = long.dropna(subset=["mw"])
    long["quarter_of_day"] = long["quarter_of_day"].astype(int)
    # Quarter N (1-96) of the day -> actual timestamp
    long["datetime"] = pd.Timestamp(day) + pd.to_timedelta(
        (long["quarter_of_day"] - 1) * 15, unit="min"
    )
    long = long.rename(
        columns={
            "Redespacho": "redespacho",
            "Sentido": "sentido",
            "Concepto": "technology",
            "Tipo Restricción": "restriction_type",
        }
    )
    return long[["datetime", "redespacho", "sentido", "technology", "restriction_type", "mw"]]


def fetch(start: str, end: str) -> pd.DataFrame:
    client = ESIOSClient()
    files = client.archives.download(
        I3DIA_ARCHIVE_ID, start=start, end=end, output_dir=str(ROOT / "data" / "raw" / "i3dia")
    )
    xls_files = [f for f in files if f.suffix.lower() == ".xls"]

    frames = [_melt_one_day(f) for f in xls_files]
    result = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    out_path = PROCESSED_DIR / "curtailment_by_technology.csv"
    result.to_csv(out_path, index=False, encoding="utf-8")
    print(f"{out_path.name}: {len(result)} rows from {len(xls_files)} day(s)")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", required=True, help="YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="YYYY-MM-DD")
    args = parser.parse_args()
    fetch(args.start, args.end)
