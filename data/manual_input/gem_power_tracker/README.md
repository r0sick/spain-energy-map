# GEM Global Integrated Power Tracker (manual, monthly)

Global Energy Monitor's full dataset is gated behind a request form — refresh
roughly monthly:

1. Go to https://globalenergymonitor.org/projects/global-integrated-power-tracker/download-data/
   and fill out the form (name/email/organization).
2. Download the `.xlsx` file and drop it in this folder (keep it as `.xlsx`
   — the pipeline picks the most recently named file).
3. Run `python scripts/parse_gem_power_tracker.py` (or the full
   `python scripts/run_pipeline.py`) and commit the updated
   `data/processed/gem_spain.*` files.

The raw file is **git-ignored** — it's a 30+MB global dataset and we only
need the Spain slice. See the main README for license terms (CC BY 4.0, with
a CC BY-NC carve-out for ~29% of Spain's records).
