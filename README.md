# Spain Energy Map

Maps Spain's electricity Programming Units (UPs) to the Market Agent that
represents each one and its generation technology, with installed MW under
management per agent. A second phase adds curtailment / technical-restriction
data published by the TSO (Red Eléctrica).

**Current scope: peninsular Spain.** Canarias, Baleares, Ceuta and Melilla run
under a separate, non-competitive dispatch regime and don't appear in the UP
registry used here — deliberately deferred, not an oversight. See
[Known gaps](#known-gaps).

## Setup

```bash
python -m venv .venv
source .venv/Scripts/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Create a `.env` file in the project root (never commit this — it's
git-ignored) with your personal ESIOS API token:

```
ESIOS_API_KEY=your_real_key_here
```

Request a token at https://www.esios.ree.es/es/pagina/api. This key is only
needed for the curtailment pipeline (`fetch_curtailment.py`,
`fetch_curtailment_by_agent.py`) — the OMIE and ESIOS-export parts of the
pipeline need no authentication at all.

## Running the pipeline

```bash
python scripts/run_pipeline.py
```

This runs, in order:

1. **`fetch_omie_lists.py`** — downloads OMIE's public, unauthenticated
   registries (`LISTA_UNIDADES.XLS`, `LISTA_AGENTES.XLS`): every bidding unit
   with its technology, and every market agent code with its company name.
   Fully automatable; see `.github/workflows/fetch-omie.yml` (runs monthly).
2. **`parse_esios_up_export.py`** — parses the most recent file in
   `data/manual_input/esios_up_export/` into a clean CSV. This file **can't
   be fetched by script** (see that folder's README) — it must be manually
   re-exported from ESIOS's website roughly monthly.
3. **`build_master_dataset.py`** — joins the two into
   `data/processed/up_master.csv` / `.json`, the dataset the dashboard reads.
   Also collapses ESIOS's 43 raw technology labels into 8 fixed groups + an
   "Otros" catch-all (`scripts/technology_groups.py`) for charting.

Separately, **`fetch_curtailment.py`** pulls technical-restriction data from
ESIOS (needs `ESIOS_API_KEY`):

```bash
python scripts/fetch_curtailment.py --start 2026-10-01 --end 2026-10-31
```

And **`fetch_curtailment_by_agent.py`** + **`curtailment_by_plant.py`** pull
the per-UP curtailment report and attribute it to agents (exact join) and to
GEM-matched plant locations (same cross-match as the map). See
[Curtailment by agent](#curtailment-by-agent-i90dia) below — the short
version: pick a date range comfortably older than ~95 days, since I90DIA is
~90-day-lagged settlement data and the most recent week or two usually
isn't published yet.

```bash
python scripts/fetch_curtailment_by_agent.py --start 2026-09-01 --end 2026-09-30
python scripts/curtailment_by_plant.py
```

## Viewing the dashboard

The site is two pages under `map/`, sharing `shared.css` (design tokens,
common components) and `theme.js` (light/dark/auto toggle). Both fetch
`data/processed/*.json` via relative paths, so they must be served over
HTTP, not opened as `file://` URLs (browsers block that fetch for local
files):

```bash
python -m http.server 8000
# then open http://localhost:8000/map/index.html
```

- **`map/index.html`** ("Resumen") — a stacked bar chart of installed MW per
  Market Agent, broken down by technology group, with filters, an agent
  search box, and a table view. "Ranking por" / "Mostrar" controls turn it
  into a story-mode ranking (e.g. "top 5 agents by Eólica MW" instead of
  always the top 20 by total) — agents with zero MW in the selected
  technology are excluded rather than padding out a short list. Below that,
  a curtailment-by-agent card (hidden until `curtailment_by_agent.json`
  exists) ranks agents by curtailment intensity or total MWh — see
  [Curtailment by agent](#curtailment-by-agent-i90dia).
- **`map/mapa.html`** ("Mapa") — the full-page interactive Leaflet map:
  GEM power plants, 220/400kV substations, and transmission/distribution
  lines, with satellite/terrain/light basemaps, a bubble-size and
  technology legend, and a status-filter control. Plants cluster at the
  national view (readable at ~3,900 operating plants) but dissolve into
  individually-clickable dots from zoom 10 onward — same pattern
  substations already use (zoom 14, since there are far more of them). See
  [Grid infrastructure](#grid-infrastructure-openstreetmap) below. Curtailed,
  GEM-matched plants also get a red ring (radius = intensity) and an extra
  line in their popup.

## Data sources & provenance

| Field | Source | Automation |
|---|---|---|
| UP code, MW capacity, technology (raw), EIC code, representing agent *code* | ESIOS "Unidades de Programación" export | Manual, ~monthly |
| Agent code → company name & role | OMIE `LISTA_AGENTES.XLS` | Automated, no auth |
| (cross-check) UP code → owning agent name & technology | OMIE `LISTA_UNIDADES.XLS` | Automated, no auth (fetched, not yet merged into the master join) |
| Curtailment by technology (fast, ~3-day lag) | ESIOS archive `I3DIA` (sheet `I3DIA03`) | Automated, needs `ESIOS_API_KEY` |
| Curtailment by individual UP (authoritative, ~90-day settlement lag) | ESIOS archive `I90DIA` (sheet `I90DIA03`) | Automated, needs `ESIOS_API_KEY`; see below |
| Plant-level coordinates, capacity, owner, status | Global Energy Monitor "Global Integrated Power Tracker" | Manual, ~monthly (request-form gated — see below) |

UP codes are cross-verified identical between ESIOS and OMIE (both are the
same underlying OMIE market codes). The join in `build_master_dataset.py`
matches ESIOS's `agent_code` (its "Sujeto del Mercado" field) against OMIE's
`LISTA_AGENTES.csv`, at a ~97% match rate — the remainder are stale/edge-case
codes and are left with no agent name rather than guessed.

## Coordinates: Global Energy Monitor

The dashboard's map plots individual power plants from GEM's **Global
Integrated Power Tracker** (`data/processed/gem_spain.csv`/`.json`),
produced by `scripts/parse_gem_power_tracker.py` from a manually-downloaded
workbook — see `data/manual_input/gem_power_tracker/README.md` for how to
get it (it's gated behind a request form, like the ESIOS export).

**Cross-matched against the UP/Agent registry** by `scripts/crossmatch_gem_up.py`,
which attaches real `lat`/`lon` to `up_master.csv` wherever a confident
match is found. There's no shared ID between the two sources — GEM
identifies plants by name, ESIOS/OMIE by UP code — so this is fuzzy name
matching (blocked by technology, scored with `rapidfuzz`, rejected if the
matched capacities differ by more than ~2.5x even when the name looks
right) and the hit rate is honestly low outside a few technologies:

| Technology | Matched | Why |
|---|---|---|
| Nuclear | 7/7 (100%) | Only 7 reactors, highly distinctive names |
| Gas / Ciclo Combinado | 14/51 (27%) | Large CCGT plants match well; small cogen/backup units don't |
| Eólica | 73/464 (16%) | Many small wind UPs use internal codes, not place names |
| Solar | 99/1,620 (6%) | Same issue, worse — thousands of small solar UPs |
| Hidráulica | 0/306 (0%) | Granularity mismatch, not a coverage gap — see below |

**Hidráulica's 0% is not "GEM doesn't have small plants."** GEM actually lists
120 operating hydro plants in Spain, including 33 under 45MW (down to 23MW) —
so GEM's coverage isn't capped at 45MW the way an earlier version of this
README claimed. The real problem, found by actually breaking down OMIE's 306
hydro UPs by naming convention:

| OMIE UP type | Count | Total MW | Matchable in principle? |
|---|---|---|---|
| `UGH.*` (river-basin aggregate) | 19 | 14,506 | No — one UP bids a whole river basin's worth of dams as a single market unit; no single GEM plant has a comparable capacity, so the `capacity_plausible()` guard correctly rejects every candidate |
| `C.H.*` (named single plant/complex) | 7 | 2,918 | Partially — e.g. `C.H. LA MUELA GENERACION` (1,511.7MW) is one UP, but GEM lists it as two phases, "Cortes La Muela I" (635MW) + "II" (882MW); a 1:1 matcher can't see that 635+882≈1,512 |
| Internally-coded (`PGOM`, `HYMALPA`, `18WHSYEGU-1234-2`, …) | 280 | 2,914 | No — same problem as the small-solar/wind tail: the UP "name" isn't a real place name at all, so there's nothing for fuzzy matching to work with |

**Does it need more data?** Only for the third bucket (280 UPs, 92% of
hydro UPs by count but just ~17% of hydro MW) — and even then, more data
would only help if it were an official UP-code↔physical-asset registry,
which doesn't appear to be publicly published (that's the gap this whole
cross-match is working around from the outside; REA/MITECO's RAIPEE
registry, evaluated separately, links to REE's own GIS data by name+
province, the same fuzzy problem one level removed). The other two buckets
(17,424 MW combined — most of hydro's installed capacity) are an
**algorithm** gap, not a data gap: the matcher is strictly 1:1, and would
need to support summing multiple GEM plants/phases against one aggregate
UP to have a chance here.

Re-run `python scripts/crossmatch_gem_up.py` after either source refreshes
to regenerate `data/processed/gem_up_crossmatch.csv`; `build_master_dataset.py`
picks it up automatically if present.

**Licensing:** GEM data is CC BY 4.0 (attribution required on sharing or
adapting). ~29% of Spain's records (flagged `cc_by_nc_subset: true`, carrying
a "TZ ID") are instead sourced from TransitionZero's Solar Asset Mapper under
CC BY-NC 4.0 — **non-commercial use only** for those specific records. Don't
drop this distinction if the dataset is ever filtered/re-exported.

**Also evaluated, not integrated:**
- An open, OSM-derived academic dataset of wind/solar farm locations
  ("Harmonised global datasets of wind and solar farm locations and power",
  Dunnett et al. 2020) on Figshare — blocked automated access when checked;
  untried via a normal browser. GEM's own data already covers this ground,
  so there's no pressing need to chase it further.
- A similarly-named repo, `ningunaparte/spain-power-plants`, cites REE's own
  ArcGIS FeatureServer (`georedservices.ree.es`) and MITECO's ELECTRA/RAIPEE
  registry as alternative plant-location sources — checked, but REE's
  terms require written authorization for reuse/extraction (not an open
  data license like OMIE's or GEM's), so not pursued further.
- REE's grid-access node endpoints
  (`ree.es/es/access_grid/getnodes?vol={220,400}&group=GI`) — clean,
  unauthenticated JSON (427 nodes @220kV, 161 @400kV), geographically
  cross-checked against our OSM substations (~85% mutual overlap within
  1km). The ~10% of REE nodes with no nearby OSM substation are
  interesting (several are named after specific plants, e.g. "SAUCELLE
  220" for the Saucelle hydro plant, suggesting these are
  generation-interconnection points rather than general substations) but,
  same issue as the ArcGIS lead: no stated reuse terms were found for this
  endpoint specifically, and it's still served from `ree.es`'s domain
  under that same restrictive general Aviso Legal. Not integrated pending
  clarification from REE.
- `tendido.org/centrales` — a well-presented independent map, but its own
  plant pages state the per-plant data (name, capacity, operator) comes
  from OpenStreetMap, not an independent source, and it only lists plants
  ≥10MW by design. Neither property helps with the long tail of small,
  internally-coded hydro/solar/wind UPs that's the actual gap here, so not
  pursued further.

## Grid infrastructure: OpenStreetMap

The map's layer control also has substations and transmission/distribution
lines — the same underlying data Open Infrastructure Map (openinframap.org)
renders, i.e. OSM's `power=*` tags, fetched directly via the public Overpass
API by `scripts/fetch_osm_grid.py` into `data/processed/osm_substations.json`
/ `osm_transmission_lines.json` / `osm_distribution_lines.json`. ODbL
licensed — attribution is in the map's own tile/overlay credits.

- Substations load eagerly (on by default), **filtered client-side to
  transmission-level 220kV/400kV only** (~881 of 12,630 fetched) — OSM's
  `voltage` tag is often multi-valued (e.g. `"220000;132000"`), so a
  substation counts if either is among its voltages. ~69% of OSM's Spain
  substations have no voltage tag at all and are excluded along with
  other-voltage ones; that's an OSM completeness gap, not a bug in the
  filter. The full fetch (all voltages) is still what `fetch_osm_grid.py`
  writes to `osm_substations.json` — only the map's rendering is narrowed
  (`SUBSTATION_KV` in `map/index.html`), so widening the filter later needs
  no re-fetch.
- Transmission and distribution lines (~25,000 / ~32,600 ways, ~9.5MB each)
  are **lazy-loaded**: nothing is fetched until the viewer actually checks
  that layer on. Distribution lines are dense enough to be most legible
  zoomed into a neighbourhood rather than viewed nationally.
- OSM completeness varies by contributor — many records have no
  name/voltage/operator tag, just a location. That's real data, not a bug.
- **Deliberately not in any scheduled CI job.** The public Overpass instance
  explicitly asks automated/heavy users to self-host rather than hit the
  shared endpoint on a schedule. Re-run `scripts/fetch_osm_grid.py` by hand
  every few months — the grid doesn't change fast enough to need more, and
  it caches raw responses in `data/raw/osm_grid/` so re-running after a
  processing tweak doesn't re-hit the API.

## Curtailment by agent (I90DIA)

`scripts/fetch_curtailment_by_agent.py` pulls ESIOS archive 34 (I90DIA),
table `I90DIA03` — technical-restriction redispatch broken down by
individual UP, filtered to `Sentido == "Bajar"` (instructed to *reduce*
output; `"Subir"` rows, instructed to increase, are a different story and
aren't used here). Unlike the GEM↔UP cross-match, **this join is exact**:
I90DIA03 already keys rows by the same UP codes used everywhere else in
this pipeline (spot-checked at 96% overlap against `up_master.csv`).

- **The lag is real, not cosmetic.** I90DIA is published ~90 days after the
  fact. Pick a date range comfortably older than ~95 days — the most recent
  1-2 weeks before "today" usually 404s/fails with a zip-parsing error
  because it isn't published yet. The monthly GitHub Action
  (`fetch-curtailment-by-agent.yml`) always targets the month that started
  ~4 months before it runs, for a safety margin.
- **"Curtailment intensity" is a proxy, not literal % of output.** It's
  curtailed MWh ÷ (installed capacity × hours in the period) — a measure of
  relative impact, not of what the agent/plant actually generated. A true
  "% of actual output" figure would need a real-generation dataset (e.g.
  P48 schedules), which isn't fetched here. The UI labels it as
  "intensidad", not "% de producción", on purpose.
- **Not attributed to substations.** There's no grid-connection dataset
  in this project telling us which substation a given UP actually connects
  to (REE's own ArcGIS portal might have that, but its terms require
  written authorization for reuse — see the git history for that
  evaluation). Guessing via nearest-substation proximity would misrepresent
  real electrical topology, so curtailment is shown at the **plant** level
  instead: on the map, a curtailed UP that also has a GEM-matched location
  gets a red ring around its existing marker (radius = intensity) and an
  extra line in its popup — it doesn't get a second, separately-clickable
  marker (an earlier version did; testing showed a hollow ring and a filled
  dot at the same point fight over which one answers a click).
- **Two output files, different fates.** `curtailment_by_agent.csv/.json`
  (small, one row per agent) is committed — it's what the dashboard reads.
  `curtailment_by_up.csv` (the full per-UP, per-quarter-hour detail, ~45MB
  for a full month) is **gitignored**, same treatment as `/data/raw/` —
  regenerable from ESIOS, not meant to accumulate in git history every
  month. `curtailment_by_plant.py` reads it locally (within the same run,
  before CI's git-add step) to produce the small, committed
  `curtailment_by_plant.json` (only the ~110 curtailed UPs that also have a
  GEM-matched location — the other ~1,100 curtailed UPs have no
  cross-matched coordinates, same caveat as the plant map layer generally).
- **Automated monthly** via `.github/workflows/fetch-curtailment-by-agent.yml`.

## Known gaps

- **Canarias / Baleares / Ceuta / Melilla** are out of scope for the UP/Agent
  registry (see above) — GEM's plant data does cover them, though, since
  it's not tied to the peninsular competitive market.
- **Installed MW vs. OMIE's own figure**: OMIE's `LISTA_UNIDADES.XLS` has no
  MW column at all; all capacity figures in the chart/table come from the
  ESIOS export.
