# Pula take-home: district crop-yield pipeline

Turns India's district crop statistics (1997–2015) into a trustworthy **yield series per district, crop and season** for pricing an area-yield index product. It loads the raw file into DuckDB unchanged, cleans and models it with an enforced primary key, runs 17 automated quality checks, matches districts to boundary polygons, and exports a 2010–2014 rice-yield layer and map.

## Run it

Requires Python 3.10+.

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run_pipeline.py
```

**One manual step, done once:** Kaggle needs a login, so the crop file can't be downloaded anonymously.
Download `crop_production.csv` from <https://www.kaggle.com/datasets/abhinand05/crop-production-in-india> and put it in `data/raw/`.
(If the `kaggle` CLI is installed with a token in `~/.kaggle/kaggle.json`, the pipeline downloads it itself.)
The boundary files are fetched automatically from the geoBoundaries API into `data/boundaries/` on the first run.

The pipeline runs in under 10 seconds and writes:

| output | what |
|---|---|
| `warehouse/pula.duckdb` | all layers: `raw`, `clean`, `mart`, `dq`, `geo` |
| `reports/dq_report.md` | every check (rule, severity, failing rows, examples, action), match rate, area check, top three issues |
| `reports/unmatched_districts.csv` | districts that names alone could not match, plus districts whose territory changed, with reason and fix |
| `outputs/district_yields.gpkg` | district polygons with average rice yield 2010–2014 (layer `rice_yield_2010_2014`) |
| `outputs/rice_yield_map.png` | static map of the same |

Other commands:

```bash
pytest                                  # 27 tests, on small fixtures (no data download needed)
python run_pipeline.py --skip-geo       # Parts A and B only
python notebooks/build_notebooks.py     # re-execute the four notebooks
```

The pricing team reads **`mart.yield_series`**: eligible rows only, yields in t/ha, with their flags.

## How it is organised

```
run_pipeline.py          entry point
src/pipeline.py          the stages in order; raw -> quality runs in ONE transaction
src/ingestion.py         fetch data; raw layer (all text, unchanged) + load log by file hash
src/cleaning.py          clean layer; name normalisation shared with geo matching
src/transformations.py   dimensions, fact table, yield, quality flags
src/data_quality.py      the checks, runner and dq_report.md
src/geospatial.py        matching, land area, plausibility, rice layer + map
src/database.py          paths, connection, SQL runner
sql/schema.sql           schemas, macros, tables with primary and foreign keys
sql/transformations.sql  clean / model / quality SQL, in three @step blocks
data/reference/          our decisions as data: crop units and ceilings, district aliases
notebooks/               the investigation behind each decision (executed, with outputs)
```

**Layers.** `raw.crop_production` holds the file as text, plus each row's line number. `clean.crop_production` is typed and tidied, with one row per raw row. In `mart`, `dim_state`, `dim_district` and `dim_crop` are the lookup tables, `fact_crop_production` holds the published figures and the yield, `fact_dq` holds our quality judgements 1:1 with the fact table, and `yield_series` is the view pricing reads.

**Fact table.** One row per **district, year, season, crop**. Primary key `(district_id, crop_year, season_code, crop_id)`, enforced by DuckDB. `yield_t_ha` = `production_t / area_ha` in tonnes per hectare. It is NULL, never 0, when area is 0, production is missing, or the crop has no tonne conversion.

**Idempotent.** Raw and clean tables are replaced, never appended to. Mart tables are dropped and recreated. IDs are hashes of names, not counters. Output files are overwritten. Two runs give identical tables (`test_idempotent`).

**Fails safely.** Steps raw → quality run in one transaction. If a blocking check fails, everything rolls back and the last good version stays (`test_blocked_run_keeps_previous_version`).

## Assumptions

- Area is in hectares and production in tonnes, as data.gov.in states, except where the data proves otherwise:
  - Cotton(lint) is in bales of 170 kg, and Jute, Mesta and Jute & mesta in bales of 180 kg (their median "yields" of 1.4 and 9.3 per ha only make sense as bales).
  - Coconut units differ by state, so it gets no yield.
- Rice and Paddy are different products (milled vs unmilled), so they are never combined.
- "Total foodgrain", "Pulses total" and "Oilseeds total" are sums of other crops, so they are excluded from pricing and from area totals.
- 2015 is a partial year (Odisha and Sikkim only) and is kept as reported. Consumers should not treat it as a full year.
- Crop yield ceilings in `data/reference/crop_reference.csv` are deliberately generous (about 1.5–2× the best district averages). They are there to catch unit errors, not to trim good years.
- Simplified boundary files are used. They are newer (2016–2018 districts) than the crop data, which drives most of the Part C findings.

## What I'd do next

1. **Add a district lineage table** from India's Local Government Directory, so each crop year joins to the district as it existed then. This fixes the 13 districts whose area check is distorted by later splits, and completes the Warangal reconstruction.
2. **Query the partner about the batch errors**: Punjab sugarcane 2011 area units, Tamil Nadu sugarcane 1997, the 2002–03 zero batches. Then record any corrections as rules in code.
3. **Add a batch-level landing check**: withhold a state-crop-year when most of its rows break the ceiling, and publish the rest (see `DESIGN.md`).
4. **Build incremental loads per partner and month** instead of a full refresh, with a history table for corrected rows (`DESIGN.md`).
5. **Validate land areas against official district areas** (Census) for a sample of districts.

## Time spent

<!-- Fill in your real times. -->
| part | time |
|---|---|
| A: ingest and model | _ |
| B: data quality | _ |
| C: geospatial | _ |
| D: design | _ |
| tests, README, restructuring | _ |
| **total** | _ |

## Sources

- Crop Production in India, Kaggle (abhinand05), originally Ministry of Agriculture via data.gov.in.
- geoBoundaries IND ADM1/ADM2 (gbOpen), via the geoBoundaries API / HDX.
- No public notebooks were reused.
