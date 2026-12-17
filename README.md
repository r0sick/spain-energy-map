# Spain Energy Map

Maps Spain's electricity generation (power plants, grid substations/nodes,
curtailment) onto an interactive dashboard and map.

**Scope: peninsular Spain** for the agent/technology dataset — Canarias,
Baleares, Ceuta and Melilla run under a separate dispatch regime and aren't
in it, though the map's plant and grid layers do include them.

## Setup

```bash
python -m venv .venv
source .venv/Scripts/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Create a `.env` file (git-ignored) with an ESIOS API token, needed only for
the curtailment pipeline:

```
ESIOS_API_KEY=your_real_key_here
```

Get one at https://www.esios.ree.es/es/pagina/api.

## Running the pipeline

```bash
python scripts/run_pipeline.py
```

Fetches/builds the agent, technology and plant-location data the dashboard
reads. OMIE and OSM fetches need no auth; the ESIOS UP export
(`data/manual_input/esios_up_export/`) has to be re-exported from ESIOS's
website by hand every so often — see that folder's own README.

Curtailment (needs `ESIOS_API_KEY`), run separately:

```bash
python scripts/fetch_curtailment_by_agent.py --start 2026-09-01 --end 2026-09-30
python scripts/build_curtailment_by_agent_history.py --year 2026
python scripts/curtailment_by_plant.py
python scripts/build_curtailment_history.py --year 2026
python scripts/build_curtailment_heatmap.py --year 2026
```

I90DIA (the underlying ESIOS report) publishes with a ~90-day settlement
lag — pick a date range older than that, or the most recent weeks will fail.

Other scripts in `scripts/` regenerate specific map layers on their own
(grid-access nodes, interconnections, region/province boundaries) — run
them directly if you need to refresh just one.

## Viewing the dashboard

```bash
python -m http.server 8000
# then open http://localhost:8000/map/index.html
```

Must be served over HTTP, not opened as `file://` — the pages fetch
`data/processed/*.json` by relative path.

- **`map/index.html`** — installed MW by market agent and technology,
  curtailment by agent (month by month and total), curtailment by grid node
  (month by month), and a plant ↔ grid-node connection search.
- **`map/mapa.html`** — the interactive map: power plants, substations,
  transmission/distribution lines, REE grid-access nodes, international and
  island interconnections, and region/province boundaries.
- **`map/heatmap.html`** — curtailment by technology as a day x hour
  heatmap per month, with an annual month x hour view you can drill down
  from into any month.

## Data sources

| What | Source |
|---|---|
| UP → agent, technology, MW | ESIOS UP export + OMIE agent/unit registries |
| Curtailment | ESIOS I90DIA (archive 34) |
| Plant locations | REE's plant registry + OpenStreetMap |
| Grid substations, lines, access nodes | OpenStreetMap + REE |
| Region/province boundaries | OpenStreetMap + Natural Earth |
| International/island interconnections | REE press/project pages, cross-checked against OpenStreetMap |

## Known limitations

- Plant ↔ grid-node assignments (on the map and in the curtailment tables)
  are **nearest-node-by-distance estimates**, not verified electrical
  connections — except for a handful of plants independently confirmed and
  marked accordingly.
- Curtailment data lags ~90 days behind real time.
- REE's plant registry is a February 2023 snapshot; Solar is sourced from
  OpenStreetMap instead specifically because of that.
- The UP/agent dataset covers peninsular Spain only.
