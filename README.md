# RIFFLE

**R**eported **I**mpacts and **F**lows **F**or **L**ow-flow **E**valuation

A catalogue of river-related drought impact reports in the contiguous United States, each linked to the gaged
basins where it can be read in the streamflow record, with the observed flow (USGS), the drought level
(U.S. Drought Monitor) and the modelled flow (NOAA National Water Model v3.0) of every episode.

It answers one question that drought impact databases leave open: *at which stream gage, and over which dates,
can a reported low-flow impact be checked?*

## What is in it

| Level | Table | One row is | Rows |
|---|---|---|---|
| 1 | `catalogue/RIFFLE_L1_impacts.csv` | a report about a river, stream, lake or reservoir (NDMC Drought Impact Reporter, since 2000) | 4,645 |
| 2 | `catalogue/RIFFLE_L2_links.csv` | a report linked to a gaged basin, with the evidence behind the link (class A to F) | 33,537 |
| 3 | `catalogue/RIFFLE_L3_episodes.csv` | a basin episode: one gage and the reports that fall within 120 days of each other | 20,252 |
| | `catalogue/RIFFLE_gages.csv` | a gage of the basin set (USGS gages assimilated by the NWM v3.0) | 8,175 |
| | `catalogue/DATA_DICTIONARY.csv` | a column of the tables above | 152 |

3,849 of the reports are linked to at least one of 5,351 gaged basins. Every episode carries the lowest 7-day
flow percentile for the time of year, the lowest 7-day flow against the 7Q2 and 7Q10 of the gage, the low-flow
spell around the reports, the Drought Monitor level of the basin, and a data window for which daily flow is
delivered. Flow and drought level are measured independently
of the reports, which is what lets the catalogue separate four cases:

| Condition | Episodes |
|---|---|
| low flow and drought (7-day flow at or below the 20th percentile, basin at D1 or worse) | 9,315 |
| low flow, no drought class on the map | 2,270 |
| drought on the map, flow not low | 3,073 |
| neither | 2,238 |
| no usable flow record at the gage | 3,356 |

## The interface

`index.html`, `explore.html` and `about.html` are a static site (no server code). The explorer filters episodes
by year, state, sector, impact type, link evidence, Drought Monitor level, flow level, basin size and
regulation; shows the hydrograph of an episode with the low-flow thresholds (buttons switch the percentile
zones, the 7Q2 and the 7Q10 on and off), the report dates and the weekly drought level; and builds a zip of the selected tables and daily flow in the browser.

To look at it locally, serve the folder (the pages fetch data files, so opening them from disk is not enough):

```bash
python -m http.server 8000
# then open http://localhost:8000
```

On GitHub, enable Pages for the `main` branch, root folder.

## Method in brief

1. **Reports.** Every report of the Drought Impact Reporter is read by a rule dictionary
   (`engine/lowflow_filter.py`) and kept when its text describes a water body: stated streamflow, a low river,
   a dry bed, navigation, hydropower, fish and habitat, river recreation, water rights, surface water supply,
   lake and reservoir levels.
2. **Links.** A report is attached to gaged basins from three kinds of evidence: the name of the water body,
   the position of the gage relative to the reported counties and cities, and the overlap between the basin
   and the reported area.

   | Class | Evidence |
   |---|---|
   | A | named water body, gage on it (a river) or first gage below it (a lake or reservoir), inside the reported area |
   | B | named water body, gage near the area (river: 150 km downstream, 50 km upstream; lake or reservoir: 150 km either way) |
   | C | named water body, statewide report |
   | D | no water body named, local report, gage inside the area, half of the basin inside the reported counties |
   | E | no water body named, regional report, basin almost entirely inside the area |
   | F | the report names a water body with no gage on it or below it; the gage is a proxy on another stream of the same area |

   A station name seldom carries the name of the lake behind the dam (Lake Lanier is recorded at *Chattahoochee
   River at Buford Dam*), so a report that names a lake or reservoir is linked through a crosswalk,
   `engine/reference/reservoir_gages.csv`: the first gage below the dam, on the river the dam closes. The dam
   comes from the National Inventory of Dams and the outline of the lake from the NHD waterbody layer; the table
   keeps the source, the identifier of the dam or lake, and the distance from dam to gage. These links keep the
   classes A to C and are marked in Level 2 by `relation` ("below the named lake or reservoir") and
   `waterbody_id`. Lake names repeat, so a lake counts for a report only when it lies in a state the report is
   tagged to and inside the reported counties or within 50 km of them or of a reported city (`link.lake_km`,
   measured from the dam less the reach of the lake); statewide reports are exempt. 1,069 reports are linked
   this way to 258 gages.

3. **Low flow.** 7-day mean flow, ranked against the same days of the year (plus and minus 15 days) in 1991
   to 2020. Flow levels F0 to F4 use the streamflow percentile classes of the Drought Monitor
   (30, 20, 10, 5, 2). Next to it, the 7Q10 and the 7Q2 of each gage (lowest 7-day mean flow expected once in
   10 and once in 2 years): annual minimum 7-day flow by climatic year (1 April to 31 March) since 1980,
   log-Pearson Type III on the logarithms of the non-zero minima, conditional probability adjustment for years
   of zero flow, at least 10 complete years. Each episode gives its lowest 7-day flow in cfs and says whether
   it reached the two statistics.
4. **Drought level of a basin.** Weekly county statistics of the Drought Monitor, averaged over the basin by
   overlap area; the level is the highest class that, with all worse classes, covers half of the basin.
5. **Episodes.** Reports at a gage closer than 120 days. The data window opens 180 days before the first
   report and closes 90 days after the last.

`about.html` gives the full description; every threshold is in `config.yaml`.

## National Water Model v3.0

The retrospective run (February 1979 to January 2023) is in the catalogue: the daily mean flow at the reach
of the gage, for 8,161 of the 8,171 gage reaches (ten carry no values in the archive). 15,410 episodes lie
entirely inside the run and 1,221 partly; episodes after January 2023 have no modelled flow.

- For 15,326 episodes the catalogue gives the lowest modelled 7-day flow as a percentile of the **model's own**
  climatology (same reference years and method as for the observations), and the flow level it falls in.
- For about 13,700 episodes it gives the skill against USGS over the data window: the Kling-Gupta efficiency
  on the daily flow, the same efficiency on inverse flow, 1 / (Q + one hundredth of the mean observed flow),
  which weighs the low flows (Pushpalatha et al., 2012; Garcia et al., 2017), and the bias. The efficiency on
  log flow is not used: its bias term depends on the unit of flow and breaks down where the mean of the logs
  is near zero (Santos et al., 2018).
- The explorer draws the modelled flow next to the observed flow, and the download packages carry both.

The yearly files of the extraction (372 MB) are not tracked. To make them again, read the archive with the
code in `idas/` (about 290 GB over the network, a little over an hour on a fast link; see `idas/README.md`),
put the 45 files in `data/nwm_retro_v3/` and run steps 07 to 09:

```bash
cd idas
python nwm_retro_v3_extract.py --test
python nwm_retro_v3_extract.py --workers 48
```

## Rebuilding

```bash
pip install -r requirements.txt
cd engine
python 01_fetch_impacts.py      # Drought Impact Reporter, rule filter
python 02_prepare_basins.py     # basins, gages, counties, county x basin overlap
python 03_fetch_usdm.py         # U.S. Drought Monitor county statistics
python 04_link_impacts.py       # Level 2: reports x gaged basins (reads reference/reservoir_gages.csv)
python 05_fetch_usgs.py         # USGS daily flow at the linked gages (about an hour)
python 06_usdm_levels.py        # drought level of every basin and every reported area
python 07_flow_metrics.py       # 7-day flow, percentiles, spells, 7Q10 and 7Q2 (and the NWM, when extracted)
python 08_build_catalogue.py    # Levels 1 to 3, data dictionary
python 09_build_site.py         # files the interface reads
python 10_idas_inputs.py        # reach list for the NWM extraction
```

Steps 01, 03 and 05 download; the rest is local. `config.yaml` points to the basin boundaries and the gage
inventory (`basin_gpkg`, `gage_inventory_source`), which live outside this repository.

The lake and reservoir crosswalk is tracked, so the steps above do not rebuild it. To refresh it (a newer
National Inventory of Dams, another basin set, other thresholds in `config.yaml`, section `reservoir`), run
`python build_reservoir_gages.py` after step 02 and before step 04. It downloads the inventory (70 MB) and the
named lakes of the NHD (about 50,000 outlines) into `data/raw/`, and also writes
`data/interim/reservoir_candidates.parquet`, which says for every lake and dam why it has a gage or not.

```
config.yaml      every path and threshold
engine/          the pipeline (engine/reference/ holds the lake and reservoir crosswalk)
idas/            NWM v3.0 retrospective extraction
catalogue/       the tables
assets/          styles, scripts and data of the interface
data/            downloads and intermediate tables (not tracked)
```

## Keep in mind

- A link says that a report can be read at a gage. It does not say that the flow at that gage caused the impact.
- Reports follow the news: populated places and navigable rivers are over-represented, and the absence of a
  report is not the absence of an impact.
- Report dates are filing dates and can trail the low flow by weeks.
- A report about a lake or reservoir is read at the first gage below it. That gage records what the dam
  releases, not the level of the lake, and the two can disagree. Lakes with no gage of the basin set within
  100 km below the dam (Lake Hartwell, Lake McConaughy, Lake Oahe), with a gage that mostly measures another
  river (Lake Oroville, Wickiup Reservoir), behind another large reservoir (Lake Norman) or with no outlet
  (Great Salt Lake) stay in class F. Lake Mead is read below Davis Dam, with Lake Mohave in between, and Lake
  Okeechobee at one of its two outlet canals.
- A report filed more than 50 km from the lake it names (a city writing about a distant supply reservoir) is
  not linked through that lake: at that distance a namesake cannot be told from the lake that is meant. And
  a gage whose station name only uses a lake as a landmark (*Virgin River above Lake Mead near Overton*,
  *Cove Creek near Lake Lure*) is not a match for a report about that lake: it records a tributary, not the
  lake or its outlet.
- Many linked gages are regulated, and every gage below a dam is. The regulation class is in every table.
- The 7Q10 and 7Q2 are computed here from the daily record since 1980. They are not the published USGS values,
  which use the whole record of each gage. Where a statistic is zero (a stream that goes dry that often), the
  episodes of that gage are not tested against it.
- The model does not know about dams and diversions, so its flow at a regulated gage is not expected to match:
  a steady release against a varying model gives a very low efficiency that says nothing about the model's
  hydrology. The efficiency on inverse flow is sensitive to the smallest flows of the window; read it with the
  bias and the two percentiles. Windows are short, so these numbers describe the episode, not the gage.

## Sources

Impact reports: National Drought Mitigation Center, Drought Impact Reporter. Drought levels: U.S. Drought
Monitor (NDMC, NOAA, USDA). Streamflow: U.S. Geological Survey, National Water Information System. Model:
NOAA National Water Model v3.0 retrospective, Registry of Open Data on AWS. County boundaries: U.S. Census
Bureau. Lakes and dams: U.S. Geological Survey, National Hydrography Dataset (waterbody layer of The National
Map); U.S. Army Corps of Engineers, National Inventory of Dams. This dataset follows the procedure adopted by
HANZE and TORRENT.

Low-flow frequency: Riggs (1972), *U.S. Geological Survey Techniques of Water-Resources Investigations*, Book 4,
Chapter B1. Skill measures: Gupta et al. (2009), *J. Hydrol.* 377, 80-91; Pushpalatha et al. (2012), *J. Hydrol.* 420-421,
171-182; Garcia et al. (2017), *Hydrol. Sci. J.* 62, 1149-1166; Santos et al. (2018), *Hydrol. Earth Syst. Sci.*
22, 4583-4591. Full references are on the About page.

A project of CIROH, the Cooperative Institute for Research to Operations in Hydrology.
