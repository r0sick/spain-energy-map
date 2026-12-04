"""
Parse the manually-exported ESIOS "Unidades de Programación" JSON.

ESIOS's UP export can't be fetched by script (see README) -- someone has to
open https://www.esios.ree.es/es/unidades-de-programacion in a browser and
click "Exportar > JSON", then drop the downloaded file into
data/manual_input/esios_up_export/. This script picks the most recent file
in that folder and produces a clean CSV with MW capacity, technology, and
the agent code representing each UP.

Field name mapping (ESIOS Spanish -> our snake_case):
  Código de UP        -> up_code
  Descripción corta    -> name_short
  Descripción larga    -> name_long
  Potencia máxima MW   -> mw_max
  Código EIC           -> eic_code
  Tipo de producción   -> technology
  Negocio              -> business_side   (Venta/Compra)
  Zona de Regulación   -> regulation_zone
  Sujeto del Mercado   -> agent_code       (join key into omie_agents.csv)
  Tipo de UP           -> up_type
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
MANUAL_DIR = ROOT / "data" / "manual_input" / "esios_up_export"
PROCESSED_DIR = ROOT / "data" / "processed"

COLUMN_MAP = {
    "Código de UP": "up_code",
    "Descripción corta": "name_short",
    "Descripción larga": "name_long",
    "Potencia máxima MW": "mw_max",
    "Código EIC": "eic_code",
    "Tipo de producción": "technology",
    "Negocio": "business_side",
    "Zona de Regulación": "regulation_zone",
    "Sujeto del Mercado": "agent_code",
    "Tipo de UP": "up_type",
}


def _latest_export() -> Path:
    files = sorted(MANUAL_DIR.glob("*.json"))
    if not files:
        raise FileNotFoundError(
            f"No ESIOS UP export found in {MANUAL_DIR}. "
            "Export it from https://www.esios.ree.es/es/unidades-de-programacion "
            "and drop the JSON file there."
        )
    return files[-1]


def _parse_mw(value: str) -> float:
    """Spanish number format: '.' = thousands separator, ',' = decimal."""
    if not value:
        return 0.0
    return float(value.replace(".", "").replace(",", "."))


def parse() -> pd.DataFrame:
    source = _latest_export()
    with source.open(encoding="utf-8") as f:
        raw = json.load(f)

    df = pd.DataFrame(raw).rename(columns=COLUMN_MAP)
    df["up_code"] = df["up_code"].str.strip()
    df["agent_code"] = df["agent_code"].str.strip()
    df["mw_max"] = df["mw_max"].apply(_parse_mw)

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(PROCESSED_DIR / "esios_up_export.csv", index=False, encoding="utf-8")
    print(f"Parsed {source.name} -> esios_up_export.csv ({len(df)} rows)")
    return df


if __name__ == "__main__":
    parse()
