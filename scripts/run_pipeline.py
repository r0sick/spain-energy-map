"""
Run the full data pipeline in order: fetch OMIE registries, parse the latest
manually-exported ESIOS UP file, then build the joined master dataset.

Usage: python scripts/run_pipeline.py
"""

from __future__ import annotations

import fetch_omie_lists
import parse_esios_up_export
import parse_gem_power_tracker
import crossmatch_gem_up
import build_master_dataset

if __name__ == "__main__":
    fetch_omie_lists.fetch_units()
    fetch_omie_lists.fetch_agents()
    parse_esios_up_export.parse()
    try:
        parse_gem_power_tracker.parse()
        crossmatch_gem_up.crossmatch()
    except FileNotFoundError as e:
        print(f"Skipping GEM power tracker / crossmatch: {e}")
    build_master_dataset.build()
