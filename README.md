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
3. **`fetch_ree_power_plants.py`** + **`fetch_osm_power_plants.py`** +
   **`build_power_plants.py`** + **`crossmatch_power_plants_up.py`** — fetch
   REE's own geocoded plant registry (authorization-gated) and
   OpenStreetMap's power=plant records for Spain (public, unauthenticated
   Overpass API), merge them split by technology, and fuzzy-match the
   result to UP codes by name, the same way step 4 below joins OMIE/ESIOS.
   See the "Coordinates" section below for why it's a merge rather than
   either source alone, the duplicate-checking this needed, and match-rate
   caveats.
4. **`build_master_dataset.py`** — joins everything into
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
matched plant locations (same cross-match as the map). See
"Curtailment by agent" below — the short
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
  power plants (from OpenStreetMap, 5 MW or larger), 220/400kV substations,
  and transmission/distribution lines, with satellite/terrain/light
  basemaps and a bubble-size and technology legend. Plants cluster at the
  national view (readable at ~1,650 plants) but dissolve into
  individually-clickable dots from zoom 10 onward — same pattern
  substations already use (zoom 14, since there are far more of them). See
  Grid infrastructure below. Curtailed, OSM-matched plants also get a red
  ring (radius = intensity) and an extra line in their popup.

## Data sources & provenance

| Field | Source | Automation |
|---|---|---|
| UP code, MW capacity, technology (raw), EIC code, representing agent *code* | ESIOS "Unidades de Programación" export | Manual, ~monthly |
| Agent code → company name & role | OMIE `LISTA_AGENTES.XLS` | Automated, no auth |
| (cross-check) UP code → owning agent name & technology | OMIE `LISTA_UNIDADES.XLS` | Automated, no auth (fetched, not yet merged into the master join) |
| Curtailment by technology (fast, ~3-day lag) | ESIOS archive `I3DIA` (sheet `I3DIA03`) | Automated, needs `ESIOS_API_KEY` |
| Curtailment by individual UP (authoritative, ~90-day settlement lag) | ESIOS archive `I90DIA` (sheet `I90DIA03`) | Automated, needs `ESIOS_API_KEY`; see below |
| Plant-level coordinates, capacity, technology | REE `gen_spain` registry (written authorization) + OpenStreetMap `power=plant` (Overpass API) for Solar/storage | Automated, no auth (REE access needs no key, but is authorization-gated, not open-licensed) |

UP codes are cross-verified identical between ESIOS and OMIE (both are the
same underlying OMIE market codes). The join in `build_master_dataset.py`
matches ESIOS's `agent_code` (its "Sujeto del Mercado" field) against OMIE's
`LISTA_AGENTES.csv`, at a ~97% match rate — the remainder are stale/edge-case
codes and are left with no agent name rather than guessed.

## Coordinates: REE + OpenStreetMap (merged)

The dashboard's map plots individual power plants from a **merge of two
sources, split by technology** (`data/processed/power_plants.csv`/`.json`,
built by `scripts/build_power_plants.py`):

- **REE's own geocoded registry** (`gen_spain` layer, REE's ArcGIS geoportal
  at `georedservices.ree.es`) for Nuclear, Hidráulica, Eólica, Gas/Ciclo
  Combinado, Carbón and Cogeneración/Biomasa/Residuos.
- **OpenStreetMap** for Solar and Almacenamiento/Híbridas.

This replaced OSM-alone (which itself had replaced Global Energy Monitor —
see "Superseded" below) once REE's registry turned out, on inspection, to
be both richer and more precisely located than either. It is used here
under a **written authorization from REE obtained by the project owner**
— not under REE's general Aviso Legal, which requires authorization for
reuse/extraction and is why this source was initially logged as "evaluated,
not integrated" (see git history / the old revision of this section).
Nothing here changes that: if that authorization is ever withdrawn, this
source needs to come out again.

### Why REE, not just OSM

REE's `gen_spain` layer (fetched by `scripts/fetch_ree_power_plants.py`,
paginated via the service's own `resultOffset`, 23,291 records) is REE's
geocoded version of the Ministry's RAIPEE/ELECTRA administrative registry.
Unlike OSM, it needs no technology inference or capacity-unit guessing —
`tecnologia` and `mw` are already clean, explicit fields on every record,
and `latitud`/`longitud` are given directly. Checked against ESIOS's
registered capacity by technology, it matches almost exactly for the
technologies that don't change fast (Nuclear 100%, Hidráulica 100%,
Eólica 92%) — far better than OSM's community-tagging coverage of the same
technologies (Nuclear 100%, Hidráulica 75%, Eólica 81%).

### Why not REE for everything: it's frozen at February 2023

Checked directly, not inferred: **every single one of the 23,291 records
shares the exact same `fecha_mod` value** (a Feb-2023 timestamp) — this is
a static snapshot, not a live-synced feed. For mature, slow-changing
technologies that barely matters. For **Solar** it matters a lot: Spain's
solar fleet has grown enormously since 2023, so REE's snapshot only covers
42% of ESIOS's *current* registered solar capacity, even though the plants
it does have check out as accurate (REE does include the well-known
mega-plants — Núñez de Balboa 499.8MW, Francisco Pizarro 479.6MW, Mula
493.7MW — correctly, just not the wave built after the snapshot). OSM,
while generally less complete than REE, isn't frozen in time, and covers
59% — still the better of the two specifically for Solar, so Solar is
sourced from OSM instead.

The same staleness also explains why **Carbón (166%) and Cogeneración
(110%) overshoot** ESIOS's current registered capacity: REE's snapshot
never marks anything as decommissioned (`baja` is the same far-future
sentinel on every record, with no exceptions), so a handful of plants
retired since February 2023 are still counted as active here. A known,
documented overcount, not a data-entry error.

### Why not OSM's "Otros" bucket too — a duplicate, not a gap

OSM's `power=plant` entries classified as "Otros" (mostly non-peninsular
diesel/fuel-oil plants on the Canary/Balearic islands, e.g. "Central
Térmica Barranco de Tirajana", 697MW) looked at first like exactly the
kind of REE-registry gap Almacenamiento/Híbridas turned out to be (REE's
own "Otros" bucket is 2 rows / 4.8MW — negligible). **Checked by
proximity before assuming that, per the request to keep duplicates under
control**: it isn't a gap. REE already has these same physical plants,
just classified by fuel/cycle type rather than bucketed as "other" —
"Central Térmica Barranco de Tirajana" (OSM, 697MW) sits 60 metres from
REE's "BARRANCO DE TIRAJANA 1, GAS 1" (646MW, tecnologia `Ciclo
combinado`); the same pattern repeats for every other named entry in
OSM's "Otros" set (Granadilla, Jinámar, Las Salinas, Los Guinchos, Ceuta,
El Palmar, Mahón, Ibiza, Formentera — all matched within ~100m to a REE
Gas/Ciclo-Combinado or Fuel-gas record of comparable MW). Including both
would have double-counted roughly 4,200MW of real island generation
capacity on the map. So "Otros" is sourced from REE (where it's ~0 at
≥5MW) and OSM's "Otros" bucket is excluded from the merge entirely — a
real limitation (REE's "Otras" category is essentially empty, so this
project currently has near-zero map coverage for whatever *doesn't* fit
REE's named technologies), not a silent gap.

**Almacenamiento/Híbridas** (battery storage, 7 OSM entries, 161MW) has no
such overlap — checked the same way, no REE record sits near any of these
— because REE's registry predates widespread battery deployment (its
`tecnologia` field has no storage category at all). OSM is the only
source for it here, and it overshoots ESIOS's own registered 9MW by a lot;
likely because standalone storage isn't yet consistently registered as
its own UP in ESIOS either. A known gap in both directions, not resolved.

### Duplicate-checking, generally

No single physical plant should appear twice in the final merge: each
`technology_group` is drawn from exactly one source (never both), so the
only way a duplicate could slip in is if a plant were misclassified into
the "wrong" group by one of the two sources. Checked two ways before
trusting this:
- **Within REE's own data**: 44 rows (22 pairs) share a `minetur` code with
  another row — all small (<0.1MW each) and all look like legitimate
  multi-phase registrations of one installation (e.g. "ARMUÑA 1" split
  0.08MW + 0.02MW), not inflated duplicates.
- **At the REE/OSM technology boundary**: checked every OSM Solar plant
  against every REE non-Solar plant within 1km — 11 close pairs found, all
  genuinely different installations sharing a site (e.g. solar built next
  to an existing wind farm), not the same plant counted twice. The
  "Otros" overlap above is the one place this check *did* find a real
  duplicate, and it's handled by exclusion, not merging.

### Overall coverage, after the merge

| Technology | ESIOS registry (MW) | Merged REE+OSM (MW) | % | Source |
|---|---|---|---|---|
| Nuclear | 7,117 | 7,117 | 100.0% | REE |
| Hidráulica | 20,338 | 19,234 | 94.6% | REE |
| Eólica | 32,074 | 29,099 | 90.7% | REE |
| Cogeneración / Biomasa / Residuos | 5,911 | 6,494 | 109.9%* | REE |
| Gas / Ciclo Combinado | 25,121 | 28,899 | 115.0%* | REE |
| Carbón y derivados | 1,942 | 3,223 | 166.0%* | REE |
| Solar | 44,909 | 26,585 | 59.2% | OSM |
| Almacenamiento / Híbridas | 9 | 161 | 1,788.9%* | OSM |
| Otros | 55 | 0 | 0.0% | (neither — see above) |
| **Total** | **137,476** | **120,812** | **87.9%** | |

\* Overshoots explained above (REE staleness re: decommissions, and/or
ESIOS under-registering storage) — not duplicate-driven; checked.

Up from OSM-alone's 106,937 MW (77.8%) and roughly on par with GEM's
111,517 MW (81.1%) — but with REE's advantage concentrated exactly where
GEM and OSM were both weak (Hidráulica, Cogeneración), not just a wash.

### Cross-matched against the UP/Agent registry

`scripts/crossmatch_power_plants_up.py` fuzzy-matches ESIOS/OMIE UP names
against this merged plant dataset (same approach as the superseded
OSM-only and GEM versions: block by `technology_group`, fuzzy name match
via `rapidfuzz`, reject if capacities differ by more than ~2.5x).
Match rate improved with the richer source, especially where REE's clean
small-installation naming helped:

| Technology | Matched (REE+OSM merge) | Matched (OSM alone) | Matched (GEM) |
|---|---|---|---|
| Nuclear | 5/7 (71%) | 5/7 (71%) | 7/7 (100%) |
| Gas / Ciclo Combinado | 10/51 (20%) | 7/51 (14%) | 14/51 (27%) |
| Eólica | 64/464 (14%) | 65/464 (14%) | 73/464 (16%) |
| Solar | 99/1,620 (6%) | 86/1,620 (5%) | 99/1,620 (6%) |
| Cogeneración / Biomasa / Residuos | 19/462 (4%) | 0/462 (0%) | -- |
| Carbón y derivados | 2/52 (4%) | 1/52 (2%) | -- |
| Hidráulica | 6/306 (2%) | 1/306 (0.3%) | 0/306 (0%) |
| Almacenamiento / Híbridas | 0/66 (0%) | 0/66 (0%) | -- |
| **Total** | **205/3,028** | **165/2,961** | -- |

Hidráulica and Cogeneración both went from essentially zero to a real,
if still small, match rate — consistent with the project's existing
finding (unchanged by this switch) that the real bottleneck is the UP
registry's own internal naming convention for the long tail of small
units ("AIBER PV02", "18WHSYEGU-1234-2"), not the quality of whichever
plant database you match against.

**Hidráulica's near-zero match rate is not "no hydro data exists."** Both
GEM and the REE+OSM merge separately list far more individual hydro
plants than OMIE's 306 hydro UPs match against. The real problem, found
by actually breaking down OMIE's 306 hydro UPs by naming convention:

| OMIE UP type | Count | Total MW | Matchable in principle? |
|---|---|---|---|
| `UGH.*` (river-basin aggregate) | 19 | 14,506 | No — one UP bids a whole river basin's worth of dams as a single market unit; no single plant record has a comparable capacity, so the `capacity_plausible()` guard correctly rejects every candidate |
| `C.H.*` (named single plant/complex) | 7 | 2,918 | Partially — e.g. `C.H. LA MUELA GENERACION` (1,511.7MW) is one UP, but the underlying plant data lists it as two phases, "Cortes La Muela I" (635MW) + "II" (882MW); a 1:1 matcher can't see that 635+882≈1,512 |
| Internally-coded (`PGOM`, `HYMALPA`, `18WHSYEGU-1234-2`, …) | 280 | 2,914 | No — same problem as the small-solar/wind tail: the UP "name" isn't a real place name at all, so there's nothing for fuzzy matching to work with |

**Does it need more data?** Only for the third bucket (280 UPs, 92% of
hydro UPs by count but just ~17% of hydro MW) — and even then, more data
would only help if it were an official UP-code↔physical-asset registry,
which doesn't appear to be publicly published (REE's own `minetur` code on
every `gen_spain` record is the closest thing found so far, but it's the
Ministry's installation registration number, not an OMIE/ESIOS UP code —
checked directly against the ELECTRA bulk export's own installation IDs,
which are plain sequential integers, not in the `minetur` format, so even
that doesn't give a clean join). The other two buckets (17,424 MW
combined — most of hydro's installed capacity) are an **algorithm** gap,
not a data gap: the matcher is strictly 1:1, and would need to support
summing multiple plant records/phases against one aggregate UP to have a
chance here.

Re-run `python scripts/fetch_ree_power_plants.py` (clears its own cache at
`data/raw/ree/gen_spain.json` manually if a refresh is wanted — it's not
re-fetched automatically once cached, same convention as the OSM fetch
scripts) and `python scripts/build_power_plants.py` +
`python scripts/crossmatch_power_plants_up.py` to regenerate;
`build_master_dataset.py` and `curtailment_by_plant.py` both pick up
`power_plants_up_crossmatch.csv` automatically if present.

**Licensing:** REE's `gen_spain` data is used under a specific written
authorization, not an open license — do not assume this permission
extends to any other use or any other part of REE's ArcGIS geoportal.
OSM data is ODbL — attribution required, and any derived database must be
shared under the same terms if redistributed.

## Superseded: Global Energy Monitor, and OSM-alone

`scripts/parse_gem_power_tracker.py` and `scripts/crossmatch_gem_up.py`
(and their outputs, `gem_spain.csv`/`.json`, `gem_up_crossmatch.csv`) are
still in the repo but no longer feed the map, `up_master.csv`, or
curtailment -- OpenStreetMap (and now the REE+OSM merge) replaced GEM, per
the match-rate comparisons above. Left in place rather than deleted
because GEM remains a legitimate, differently-sourced cross-check (e.g.
its lifecycle status field -- operating/under construction/announced/
retired -- which neither REE nor OSM reliably carries). Needs a
manually-downloaded workbook to regenerate (gated behind a request form)
-- see `data/manual_input/gem_power_tracker/README.md`.

`scripts/crossmatch_osm_up.py` and its output `osm_up_crossmatch.csv` are
similarly still in the repo but superseded in turn by
`crossmatch_power_plants_up.py` / `power_plants_up_crossmatch.csv`, once
REE was added to the merge -- `fetch_osm_power_plants.py` itself is still
live and still run by the pipeline, just as one of the two inputs to
`build_power_plants.py` now rather than the map's sole source.

**Licensing, if anyone does regenerate the GEM path:** GEM data is CC BY 4.0
(attribution required on sharing or adapting). ~29% of Spain's records
(flagged `cc_by_nc_subset: true`, carrying a "TZ ID") are instead sourced
from TransitionZero's Solar Asset Mapper under CC BY-NC 4.0 -- non-commercial
use only for those specific records.

## Also evaluated, not integrated
- An open, OSM-derived academic dataset of wind/solar farm locations
  ("Harmonised global datasets of wind and solar farm locations and power",
  Dunnett et al. 2020) on Figshare — blocked automated access when checked;
  untried via a normal browser. GEM's own data already covers this ground,
  so there's no pressing need to chase it further.
- A similarly-named repo, `ningunaparte/spain-power-plants`, first flagged
  REE's ArcGIS FeatureServer (`georedservices.ree.es`) and MITECO's
  ELECTRA/RAIPEE registry as alternative plant-location sources. The
  ArcGIS one is no longer just "evaluated, not integrated" -- see
  "Coordinates: REE + OpenStreetMap (merged)" above, now that a written
  authorization is in place. The ELECTRA/RAIPEE bulk export itself
  (`energia.serviciosmin.gob.es`) was separately downloaded and checked as
  a possible exact join key for REE's `minetur` registration codes -- its
  `IdInstalacion` field turned out to be a plain sequential integer, not
  the "RE-XXXXXX" format `minetur` uses, so no clean join exists; it
  remains useful only as an independent aggregate-capacity cross-check
  (71,727 installations, ~162,674 MW active peninsular, in kW in the raw
  file -- caught before reporting the wrong units, see commit history).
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

## Grid-access nodes: REE (`access_grid/getnodes`)

The map's layer control also has a **"Nodos de acceso 220/400 kV (REE)"**
overlay, off by default. Source is REE's own `access_grid/getnodes` endpoint
(`ree.es/es/access_grid/getnodes?vol={220,400}&group=GI`) — clean,
unauthenticated JSON (427 nodes @220kV, 161 @400kV), fetched by
`scripts/fetch_ree_grid_nodes.py` into `data/processed/ree_grid_nodes.csv`/
`.json`. Used here under a **written authorization from REE obtained by the
project owner** — same arrangement as the `gen_spain` plant registry above,
but for this specific endpoint: unlike the ArcGIS geoportal, this one is
served from `ree.es` itself, under REE's general Aviso Legal, which
requires authorization for reuse/extraction. If that authorization is ever
withdrawn, this source needs to come out again, same caveat as `gen_spain`.
This was logged as "evaluated, not integrated" before that authorization
was in place; see git history for the old revision of this section.

`scripts/crossmatch_ree_grid_nodes.py` cross-checks every node against OSM's
substations by proximity (≤1km, same Haversine helper the plant-merge
duplicate checks use) — **93.7% matched** (checked directly; an earlier,
pre-integration spot-check had estimated ~85%, a smaller/rougher sample).
The unmatched ~6% are the actually interesting ones, so the map flags them
with a distinct color/ring rather than hiding them: several are named after
a specific plant (e.g. "BARRANCO TIRAJANA 220", "SAUCELLE 220") rather than
a general substation name, suggesting these are
generation-interconnection points OSM contributors wouldn't separately map
as a substation. This is **still a purely visual reference layer** — node
names aren't matched against plant/UP names (that would need its own fuzzy
cross-match, like the plant↔UP one), so curtailment is not attributed to
these nodes; see "Known gaps" below.

## Interconnections (international borders, islands, Ceuta)

The map's layer control also has an **"Interconexiones (fronteras, islas,
Ceuta)"** overlay, on by default (17 entries, cheap). Unlike every other
grid layer in this project, there is no single dataset to fetch for this —
neither OSM nor REE tags "this is an interconnection" as one coherent
feature. `scripts/fetch_interconnections.py` instead:

1. Hardcodes the list of known interconnections, each naming the
   substation at both ends, sourced from REE's own press releases and
   project pages (one `source_url` per entry — see the script or any
   interconnection's map popup). No single REE page lists every
   interconnection with substation names; this list was assembled from
   several separate REE announcements (found via web search, 2026-12-11):
   - **France** (4 AC lines + 1 underground DC): Vic–Baixas, Arkale–Argia,
     Hernani–Argia, Biescas–Pragnères (all from a 2011 REE document on
     north-eastern Catalonia's supply), plus the INELFE HVDC underground
     link Santa Llogaia–Baixas (2015, 320kV, 64.5km, converter stations at
     each end — the straight line this map draws between them is nowhere
     near the real underground route).
   - **Portugal** (2 AC lines): Cartelle–Lindoso (400kV double circuit,
     1,400MW), and the new 2026 Fontefría–Viana do Castelo line (raises
     total exchange capacity to 4,200MW ES→PT / 3,500MW PT→ES). Also
     included: the Guillena–Puebla de Guzmán 400kV segment (2014) — this
     is the **Spanish-only** internal reinforcement that feeds the
     crossing toward Tavira, Portugal; the Portuguese-side substation
     for that specific crossing wasn't confirmed in the sources checked,
     so only the Spanish segment is drawn, with a note.
   - **Morocco** (1 submarine AC link, 2 cables): Tarifa–Fardioua (1997 +
     2006), capacity per REE's own exchange table: 900MW ES→MA / 600MW
     MA→ES (an older source cites 700MW for the first cable alone —
     discrepancy not resolved; REE's own table is used).
   - **Mainland–Balearics** (1 HVDC link): the **Rómulo** project,
     Morvedre (Sagunto, Valencia, 400kV)–Santa Ponça (Calvià, Mallorca,
     220kV), ±250kV, 400MW, in service since 2011. Note: this is
     sometimes assumed to land near Dénia — it doesn't; REE's own project
     page names Morvedre/Sagunto as the peninsular converter station.
   - **Balearics, internal** (4 links): Santa Ponça–Torrent (Mallorca↔
     Ibiza, 132kV AC, in service ~2015, the world's longest AC submarine
     link of its kind); Torrent–Formentera (Ibiza↔Formentera, 132kV AC,
     2024–2025, Formentera now covers 100% of its demand through this
     link per REE); Ciutadella–Cala Mesquida (Mallorca↔Menorca, 132kV AC,
     in service since 2020, replacing a 1978–2017 cable); and a second,
     **planned, not-yet-built** Mallorca↔Menorca link, Sant Martí (new,
     Alcúdia)–Lithica (new, Ciutadella), in public consultation since
     Feb 2026 — included so the map distinguishes "built" from
     "proposed," not to imply it already exists.
   - **Mainland–Ceuta** (1 link): Algeciras–Virgen de África, 132kV AC,
     energized Aug 2026, Ceuta's first transmission-grid substation
     (previously diesel-only). Independently corroborated as live: an
     October 2026 Ceuta blackout was traced to a fault at the Algeciras
     end.
   - **Canary Islands, internal** (2 links): Playa Blanca–La Oliva
     (Lanzarote↔Fuerteventura, 132kV, 2022 — a separate, older 66kV
     cable between the same two islands, 2005, also exists and isn't
     drawn separately); Chío–El Palmar (Tenerife↔La Gomera, 66kV,
     submarine tendido completed Feb 2026 — **no source found confirms
     the link has actually entered commercial service yet**, so its
     `status` field says exactly that rather than assuming either way).
   - **Checked and confirmed NOT to exist** (so not in the dataset, as a
     deliberate negative finding rather than a silent omission): a
     **Melilla** link, to either the peninsula or Morocco (Melilla runs
     an isolated, largely diesel-fueled grid); and a **mainland↔Canarias**
     link (Spain's own submissions to the EU cite distance and cost as
     prohibitive — each Canary island's grid is isolated from the
     peninsula, even though several, as above, now have links to their
     island neighbors).
2. Queries Overpass separately per region in `REGIONS` — `border`
   (Spain + the French side of the Pyrenees/Basque border + northern
   Portugal/the Algarve + northern Morocco), `baleares`, and `canarias` —
   for every `power=substation`, caching each region's raw response
   separately under `data/raw/interconnections/`, then matches each
   hardcoded substation name **only against its own declared region's**
   results.
3. For any end that still has no OSM match, falls back to geocoding the
   place name via the public Nominatim API (same pattern as
   `scripts/fetch_osm_regions.py`) — e.g. there's no OSM substation
   tagged "El Palmar" on La Gomera, so that end instead gets the
   geocoded location of El Palmar itself. This is explicitly
   lower-confidence ("the town is roughly here", not "the substation is
   exactly here") and is marked as such: `location_source` is
   `"osm_substation"` or `"nominatim_place"` per end, the map draws the
   geocoded ones with a hollow/dashed marker instead of a solid dot, and
   every popup says so in words.
4. Writes `data/processed/interconnections.json`: one entry per
   interconnection, with each end's coordinates (`null` if neither OSM
   nor Nominatim found anything — true only for Fardioua, Morocco).

**A plain substring match on substation names is unreliable by itself** —
an early version of this script matched "Vic" (the Spanish town/
substation near Barcelona) to a French street-furniture pole named
"VICTOR HUGO", just because "vic" is a substring of "victor". Fixed by
stripping known OSM substation-name prefixes first (`Subestación de `,
`Subestació de `, `Subestação do/da `, `Poste électrique de `, `SET `,
etc. — including **bare** variants with no trailing "de/do/da", needed
for names like "Subestación Formentera") and requiring an **exact** match
on what's left, trying the longest/most-specific prefix first so a bare
prefix never gets stripped before a more specific one that also matches
(see `core_name` in the script); where several substations still share a
core name (e.g. Guillena has one generic "Subestación de Guillena" plus
three solar-plant-specific ones also named after the town), the shortest/
most generic original name wins.

**A single wide search box isn't enough disambiguation either**, once
Baleares/Canarias were added — "Sant Martí" matches a real substation
near Alcúdia, Mallorca, *and* a real, unrelated one near Barcelona, ~250km
away; whichever the shortest-name tiebreak preferred would've been a
coin-flip. Fixed by splitting Overpass into three separate regional
queries (`REGIONS`: `border`/`baleares`/`canarias`) and having each
interconnection end declare which one to search, so a same-named feature
in the wrong region is excluded by construction rather than by a
heuristic.

Every match is still just "an OSM substation (or geocoded place) with
this name exists" — not independent proof that's the real interconnection
point — so each entry carries a `verified_by` field:
`"ree_named + osm_matched"` (9 of 17), `"ree_named + place_geocoded"` (7 of
17 — at least one end is a Nominatim fallback), or `"ree_named_only"`
(1 of 17 — Tarifa–Fardioua, Moroccan end unmatched by either method; no
source found even gives it consistent coordinates, let alone a
consistent spelling — "Ferdjioua" in French-language material). The map
never draws a line for a one-sided match, and every line/marker popup
says plainly that the route shown is a straight schematic segment, not
the real cable/line path.

Note on the map's default view: the Canary Islands (~27–29°N, 13–18°W)
sit well outside the default view centered on `[40.3, -3.7]` at zoom 6 —
the legend's "Interconexiones" note says so explicitly, rather than
leaving those three links to render silently off-screen with no
indication they exist.

## Region and province boundaries

The map's layer control also has **"Comunidades Autónomas"** (on by default)
and **"Provincias"** (off by default — the two outline sets would otherwise
double-draw the same line, in two different styles, along every
single-province region's border: Madrid, Asturias, Cantabria, Murcia,
Navarra, La Rioja) overlays. Both are outline-only, purely visual reference
layers: no data is attached to either, and nothing on the map filters by
them. Hovering a region/province highlights it and shows its name; that's
the extent of the interactivity, deliberately — no click-to-filter.

- **Comunidades Autónomas** (17 + Ceuta + Melilla, `scripts/fetch_osm_regions.py`
  → `data/processed/regions.geojson`, ~260KB): OpenStreetMap's own
  administrative boundary relations, resolved to simplified GeoJSON via the
  public [Nominatim](https://nominatim.org) search API (`polygon_geojson=1`,
  `polygon_threshold=0.01` for ~1km server-side simplification) rather than
  Overpass — avoids re-implementing OSM's multipolygon ring-assembly
  algorithm from raw way/relation data just to draw 19 outlines. ODbL
  licensed, same as the rest of this project's OSM data. Not in
  `run_pipeline.py` or any scheduled job (Nominatim's usage policy caps
  automated use at ~1 request/second — fine for 19 one-off lookups run by
  hand), and it caches each region's raw response in `data/raw/osm_regions/`.
- **Provincias** (50 provinces + Ceuta + Melilla, `scripts/fetch_provinces.py`
  → `data/processed/provinces.geojson`, ~320KB): sourced from
  [Natural Earth](https://www.naturalearthdata.com)'s admin-1 dataset
  instead — public domain, no permission needed, and already ships Spain's
  52 provincial polygons pre-assembled at a reasonable file size, so there
  was no reason to make 52 sequential Nominatim requests (slower, more
  points of failure) for the same visual-reference purpose. Needs the 10m
  resolution file specifically — the 50m/110m versions only subdivide a
  handful of large countries and drop Spain's provinces entirely (checked
  directly).

Administrative boundaries don't change, so neither script needs re-running
unless the simplification tolerance changes.

**Hover implementation note:** both layers sit in their own Leaflet pane,
below the default `overlayPane` the plant/grid canvas uses, specifically so
they never visually cover plant markers. That also means Leaflet's own
per-path hover events never fire on them — a pane below another never
receives pointer events at all, because the canvas above is a single
rectangle that's opaque to hit-testing across its whole area regardless of
what's actually painted on it (confirmed by testing: dispatching a
`mouseover` event directly worked fine, real mouse movement never triggered
it). Fixed by driving hover from the map's own `mousemove` instead, with a
plain point-in-polygon test — see `pointInGeometry`/`makeBoundaryLayer` in
`map/mapa.html`.

## Curtailment by agent (I90DIA)

`scripts/fetch_curtailment_by_agent.py` pulls ESIOS archive 34 (I90DIA),
table `I90DIA03` — technical-restriction redispatch broken down by
individual UP, filtered to `Sentido == "Bajar"` (instructed to *reduce*
output; `"Subir"` rows, instructed to increase, are a different story and
aren't used here). Unlike the OSM↔UP cross-match, **this join is exact**:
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
- **Not attributed to substations/nodes on the map itself.** There's no
  grid-connection dataset in this project telling us which substation or
  grid-access node a given UP actually connects to -- REE's `gen_spain`
  layer doesn't carry that either, it's plant locations, not connection
  points. On the map, curtailment stays at the **plant** level: a curtailed
  UP that also has a matched location gets a red ring around its existing
  marker (radius = intensity) and an extra line in its popup — it doesn't
  get a second, separately-clickable marker (an earlier version did;
  testing showed a hollow ring and a filled dot at the same point fight
  over which one answers a click). The dashboard's month-by-month "top 15
  nodes" table (below) *does* roll curtailment up to the nearest grid node
  — clearly labeled there as a proximity estimate, not a verified
  connection, same caveat as everywhere else this project guesses at
  topology by distance.
- **Two output files, different fates.** `curtailment_by_agent.csv/.json`
  (small, one row per agent) is committed — it's what the dashboard reads.
  `curtailment_by_up.csv` (the full per-UP, per-quarter-hour detail, ~45MB
  for a full month) is **gitignored**, same treatment as `/data/raw/` —
  regenerable from ESIOS, not meant to accumulate in git history every
  month. `curtailment_by_plant.py` reads it locally (within the same run,
  before CI's git-add step) to produce the small, committed
  `curtailment_by_plant.json` (only the ~114 curtailed UPs that also have a
  matched location — the other ~1,100 curtailed UPs have no cross-matched
  coordinates, same caveat as the plant map layer generally).
- **Automated monthly** via `.github/workflows/fetch-curtailment-by-agent.yml`.

## Curtailment history by month, per grid node (I90DIA, full year)

`scripts/build_curtailment_history.py` is the multi-month version of the
two scripts above, built to answer "which node looked saturated in month
X" rather than just "right now": for every full calendar month safely past
I90DIA's ~90-day settlement lag, it fetches that month, attributes curtailed
MWh to plants (same join as `curtailment_by_plant.py`), then groups those
plants by their nearest REE grid-access node — reusing the already-committed,
precomputed `plant_nearest_node.csv` (straight-line distance, **not** a
verified electrical connection; see "Grid-access nodes" above) rather than
recomputing distances every run, since plant and node locations don't change
month to month. Rows with a nearest-node distance over 20km are flagged
(`weak_count`) but still included, not dropped.

```bash
python scripts/build_curtailment_history.py --year 2026
```

Powers the "Top 15 nodos de red más curtailados, por mes" table on
`index.html`, with a month selector — output is
`data/processed/curtailment_history.json`, one entry per confirmed month
(`period_days` is the number of days actually fetched that month, not the
calendar length, so a partial month's figures aren't diluted against days
that aren't in the data; `days_failed` says how many were excluded).

Fetches day-by-day rather than as one range call, which surfaced two real
bugs in the shared I90DIA pipeline (both fixed in
`fetch_curtailment_by_agent.py`, so the single-period scripts above benefit
too):

- **ESIOS changed the I90DIA03 CSV's encoding mid-2026, without notice.**
  January's files are UTF-8 with a BOM; September's are plain Latin-1 — same
  columns, different bytes (confirmed by inspecting the raw bytes of both).
  A hardcoded `encoding="latin-1"` doesn't raise on the wrong encoding, it
  just mangles accented column names like "Unidad de Programación" into
  something that no longer matches, so the UP-code column silently
  disappears and every row from an affected month gets dropped.
  `_parse_one_day` now tries `latin-1` then `utf-8-sig`, keeping whichever
  one actually produces the `up_code` column.
- **One bad day crashed a whole month's fetch.** `archives.download()`'s own
  date-range loop only catches a failure at the request/configure step; a
  day that downloads but isn't a valid zip raises uncaught and kills the
  rest of the range (hit for real on 2026-08-24, which otherwise would have
  cost all of August 24–31, not just the one bad day).
  `fetch_month_resilient()` fetches one day at a time with its own
  try/except, so a single bad day is skipped and logged, not fatal.

A full-year run makes ~350 individual day requests (lightweight metadata
calls for already-cached days, full downloads otherwise) and can take
several minutes; the raw per-day cache under `data/raw/i90dia/` can reach
several GB for a full year — **gitignored**, same treatment as `/data/raw/`
generally, regenerable from ESIOS rather than meant to accumulate in git.

## Known gaps

- **Canarias / Baleares / Ceuta / Melilla** are out of scope for the UP/Agent
  registry (see above) — both REE's `gen_spain` layer and OSM's plant data
  do cover them, though, since neither is tied to the peninsular
  competitive market (confirmed directly: REE's registry alone has 1,392
  non-peninsular installations).
- **"Otros" (non-peninsular diesel/fuel-oil plants, OSM's own bucket for
  them) is deliberately excluded from the plant map**, not missing by
  accident — see "Coordinates" above. REE already has this capacity under
  Gas/Ciclo Combinado or Fuel-gas; including OSM's copy too would have
  double-counted roughly 4,200MW of real island generation.
- **Installed MW vs. OMIE's own figure**: OMIE's `LISTA_UNIDADES.XLS` has no
  MW column at all; all capacity figures in the chart/table come from the
  ESIOS export.
