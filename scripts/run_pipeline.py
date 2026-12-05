"""
Run the full data pipeline in order: fetch OMIE registries, parse the latest
manually-exported ESIOS UP file, fetch REE's and OSM's plant locations,
merge them, cross-match the merge to UPs, then build the joined master
dataset.

Usage: python scripts/run_pipeline.py
"""

from __future__ import annotations

import fetch_omie_lists
import parse_esios_up_export
import fetch_ree_power_plants
import fetch_osm_power_plants
import build_power_plants
import crossmatch_power_plants_up
import build_master_dataset

if __name__ == "__main__":
    fetch_omie_lists.fetch_units()
    fetch_omie_lists.fetch_agents()
    parse_esios_up_export.parse()
    fetch_ree_power_plants.fetch()
    fetch_osm_power_plants.fetch()
    build_power_plants.build()
    crossmatch_power_plants_up.crossmatch()
    build_master_dataset.build()
