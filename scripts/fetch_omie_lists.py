"""
Download OMIE's public registries of programming units and market agents.

Both files are static, unauthenticated downloads published by OMIE (the
Iberian market operator) and refreshed by them on an ongoing basis:
  - LISTA_UNIDADES.XLS: every bidding unit (UP), its owning agent and technology.
  - LISTA_AGENTES.XLS:  every market agent code, company name, and role.

No API key needed. Run this on a schedule (see .github/workflows/) to keep
data/processed/omie_units.csv and omie_agents.csv current.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import httpx
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw" / "omie"
PROCESSED_DIR = ROOT / "data" / "processed"

UNITS_URL = "https://www.omie.es/sites/default/files/dados/listados/LISTA_UNIDADES.XLS"
AGENTS_URL = "https://www.omie.es/sites/default/files/dados/listados/LISTA_AGENTES.XLS"


def _download(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        r = client.get(url)
        r.raise_for_status()
        dest.write_bytes(r.content)
    return dest


def fetch_units() -> pd.DataFrame:
    stamp = dt.date.today().isoformat()
    raw_path = _download(UNITS_URL, RAW_DIR / f"LISTA_UNIDADES_{stamp}.xls")

    df = pd.read_excel(raw_path, engine="xlrd", header=3)
    df = df.dropna(axis=1, how="all")
    df.columns = [
        "up_code",
        "description",
        "owner_agent_name",
        "ownership_pct",
        "unit_type",
        "zone",
        "technology",
    ]
    df["up_code"] = df["up_code"].astype(str).str.strip()
    df["owner_agent_name"] = df["owner_agent_name"].str.strip()

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(PROCESSED_DIR / "omie_units.csv", index=False, encoding="utf-8")
    return df


def fetch_agents() -> pd.DataFrame:
    stamp = dt.date.today().isoformat()
    raw_path = _download(AGENTS_URL, RAW_DIR / f"LISTA_AGENTES_{stamp}.xls")

    df = pd.read_excel(raw_path, engine="xlrd", header=3)
    df = df.dropna(axis=1, how="all")
    df.columns = ["agent_code", "agent_name", "agent_type"]
    df["agent_code"] = df["agent_code"].astype(str).str.strip()
    df["agent_name"] = df["agent_name"].str.strip()

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(PROCESSED_DIR / "omie_agents.csv", index=False, encoding="utf-8")
    return df


if __name__ == "__main__":
    units = fetch_units()
    agents = fetch_agents()
    print(f"omie_units.csv: {len(units)} rows")
    print(f"omie_agents.csv: {len(agents)} rows")
