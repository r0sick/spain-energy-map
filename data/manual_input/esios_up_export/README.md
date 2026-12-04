# ESIOS UP export (manual, monthly)

ESIOS's "Unidades de Programación" page (https://www.esios.ree.es/es/unidades-de-programacion)
is a JavaScript app behind an anti-bot layer; there is no plain URL we can
fetch this from in a script. Refresh it by hand, roughly monthly:

1. Open https://www.esios.ree.es/es/unidades-de-programacion in a browser.
2. Use the page's export control to download the data as **JSON**.
3. Drop the downloaded file in this folder (keep the original filename, or
   anything ending in `.json` — the pipeline always picks the most recently
   named file).
4. Run `python scripts/parse_esios_up_export.py` (or the full
   `python scripts/run_pipeline.py`) and commit the updated
   `data/processed/*.csv`/`*.json` files.

Older exports can stay here for history, or be deleted — only the latest one
is used.
