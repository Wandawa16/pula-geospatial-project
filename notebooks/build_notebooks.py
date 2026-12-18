"""Builds and executes the four notebooks (so they are committed with their outputs).

    python notebooks/build_notebooks.py

The notebooks explain and explore; the pipeline itself lives in src/ and runs
with `python run_pipeline.py`. Notebooks import from src/ so the two never drift.
"""
from pathlib import Path

import nbformat as nbf
from nbclient import NotebookClient

HERE = Path(__file__).parent

SETUP = '''import sys
from pathlib import Path
ROOT = Path.cwd().parent
sys.path.insert(0, str(ROOT))

import duckdb, pandas as pd
pd.set_option("display.max_rows", 60); pd.set_option("display.width", 200)
from src import database as db'''


def md(t):
    return nbf.v4.new_markdown_cell(t)


def code(t):
    return nbf.v4.new_code_cell(t)


NOTEBOOKS = {
"01_data_acquisition.ipynb": [
    md("""# 01 · Data acquisition and the raw layer

**Goal:** get the two partner deliveries and load the crop CSV into DuckDB *unchanged*, as the raw layer.

- Crop statistics: `crop_production.csv` (Kaggle, originally data.gov.in) → `data/raw/`
- Boundaries: geoBoundaries IND ADM1 + ADM2, simplified → `data/boundaries/`

Neither file is committed. `src/ingestion.py` downloads the boundaries from the geoBoundaries API and explains the one manual Kaggle step."""),
    code(SETUP + "\nfrom src import ingestion\n\nfor p in [db.CROP_CSV, db.ADM1_FILE, db.ADM2_FILE]:\n    print(f'{p.relative_to(ROOT)}: {\"present\" if p.exists() else \"MISSING\"}, {p.stat().st_size/1e6:.1f} MB')"),
    md("""## Why load raw as text?

The raw layer should be exactly what the partner sent. Reading every column as text (`dtype=str`, `keep_default_na=False`) means nothing is coerced on the way in: an empty Production cell stays `""` instead of becoming `NaN`, and a malformed number is kept as typed. Typing happens later, in the clean layer, where failures can be counted."""),
    code("raw = ingestion.read_raw(db.CROP_CSV)\nprint(raw.shape)\nprint(raw.dtypes)\nraw.head()"),
    code("# Whitespace and empty strings survive untouched\nraw.loc[raw.Production == '', ['State_Name', 'District_Name', 'Crop_Year', 'Season', 'Crop', 'Area', 'Production']].head(3).map(repr)"),
    md("""## Loading into DuckDB

`load_raw` uses `CREATE OR REPLACE`, never `INSERT`: loading the same file twice gives the same table. The file's SHA-256 goes into `meta.load_log`, upserted on the hash, so every delivery is traceable.

A scratch database is used here so the notebook doesn't touch the pipeline's warehouse."""),
    code("con = duckdb.connect()   # in-memory scratch DB\nfrom src import transformations\ntransformations.create_schema(con)\ninfo = ingestion.load_raw(con, db.CROP_CSV)\ninfo = ingestion.load_raw(con, db.CROP_CSV)   # twice on purpose\nprint(info)\ncon.sql('SELECT count(*) AS rows FROM raw.crop_production').df()"),
    code("con.sql('SELECT source_file, row_count FROM meta.load_log').df()   # still one row after two loads"),
    md("**Result:** 246,091 rows, 7 columns as documented, loaded unchanged. Next: what is actually in it (02)."),
],

"02_exploratory_analysis.ipynb": [
    md("""# 02 · Exploratory analysis

**Goal:** find out what the data really contains before deciding how to clean and model it. Every decision in `sql/` and `data/reference/` traces back to a finding here."""),
    code(SETUP + "\ncon = duckdb.connect(str(db.DB_PATH), read_only=True)   # built by run_pipeline.py\nq = lambda s: con.sql(s).df()"),
    md("## 1. Text: hidden whitespace in categories"),
    code("q(\"\"\"SELECT '\"' || Season || '\"' AS season_as_delivered, count(*) AS n\n   FROM raw.crop_production GROUP BY 1 ORDER BY 2 DESC\"\"\")"),
    code("q(\"\"\"SELECT '\"' || State_Name || '\"' AS state FROM raw.crop_production\n   WHERE State_Name <> trim(State_Name) GROUP BY 1\"\"\")"),
    md("Every Season value and two state names carry trailing spaces → the clean layer trims and upper-cases names used as keys (`clean.norm_name`)."),
    md("## 2. Coverage: years, states, districts"),
    code("q('SELECT crop_year, count(*) AS n FROM clean.crop_production GROUP BY 1 ORDER BY 1').T"),
    md("2015 has only 562 rows (Odisha and Sikkim): a partial year, which matters if anyone averages \"the last 5 years\"."),
    code("q(\"\"\"SELECT district_name, list(DISTINCT state_name) AS states FROM clean.crop_production\n   GROUP BY 1 HAVING count(DISTINCT state_name) > 1\"\"\")"),
    md("Six district names exist in two states → a district is always **state + district**, never the name alone (enforced by `UNIQUE (state_id, district_name)` in `dim_district`)."),
    md("## 3. Is the natural key unique?"),
    code("q(\"\"\"SELECT count(*) AS duplicate_keys FROM (\n     SELECT 1 FROM clean.crop_production GROUP BY state_name, district_name, crop_year, season, crop_name\n     HAVING count(*) > 1)\"\"\")"),
    md("No duplicates in this delivery. The check stays in the pipeline (C04) because the next delivery may not be so clean."),
    md("## 4. Units: what does a \"yield\" of each crop look like?"),
    code("q(\"\"\"SELECT crop_name, count(*) AS n,\n          round(median(production_value / area_ha), 2) AS median_raw_ratio,\n          round(max(production_value / area_ha)) AS max_raw_ratio\n   FROM clean.crop_production WHERE area_ha > 0\n     AND crop_name IN ('Rice','Paddy','Wheat','Maize','Cotton(lint)','Jute','Mesta','Coconut','Sugarcane','Onion','Total foodgrain')\n   GROUP BY 1 ORDER BY 1\"\"\")"),
    md("""What this tells us:

- **Cotton 1.4 and Jute 9.3 per ha** can't be tonnes; they are **bales** (170 kg and 180 kg). Converted → 0.23 and 1.68 t/ha, realistic for India.
- **Coconut** has no single unit (see below) → no yield.
- **Rice vs Paddy**: paddy is unmilled (~1.5× heavier) → kept as separate crops, never mixed.
- **Total foodgrain** (and Pulses total, Oilseeds total) are sums of other crops → would double count.
- Maxima like 88,000 t/ha for sugarcane are impossible → plausibility checks (03)."""),
    code("q(\"\"\"SELECT state_name, round(median(production_value / area_ha), 1) AS median_per_ha, count(*) AS n\n   FROM clean.crop_production WHERE crop_name = 'Coconut' AND area_ha > 0 GROUP BY 1 ORDER BY 2\"\"\")"),
    md("Coconut medians range from ~3 to ~11,000 per hectare by state: some states report nuts, others thousands of nuts or tonnes. No single factor fixes that, so coconut gets no t/ha yield (`to_tonnes_factor` left empty in `data/reference/crop_reference.csv`)."),
    md("## 5. Missing vs zero production"),
    code("q(\"\"\"SELECT count(*) FILTER (WHERE production_value IS NULL) AS missing,\n          count(*) FILTER (WHERE area_ha > 0 AND production_value = 0) AS zero_on_planted_area,\n          count(*) FILTER (WHERE area_ha = 0 AND production_value > 0) AS production_without_area\n   FROM clean.crop_production\"\"\")"),
    md("3,730 missing (NULL, never 0) and 3,523 zeros on planted area. Whether those zeros are real crop failures is the key question of 03."),
    md("## 6. The resulting model"),
    code("q('SELECT * FROM mart.fact_readable LIMIT 5')"),
    code("q(\"\"\"SELECT crop_name, production_unit, round(median(yield_t_ha), 2) AS median_yield_t_ha\n   FROM mart.fact_readable WHERE crop_name IN ('Rice','Wheat','Cotton(lint)','Jute','Coconut','Sugarcane')\n   GROUP BY ALL ORDER BY 1\"\"\")"),
    md("One row per **district, year, season, crop** (primary key enforced), `yield_t_ha` in tonnes per hectare, NULL (not 0) where it can't be computed."),
],

"03_data_quality_investigation.ipynb": [
    md("""# 03 · Data quality investigation

**Goal:** find the problems that would distort a yield series used for insurance pricing, and decide for each whether to **fix**, **flag** or **exclude**. The rules live in `src/data_quality.py` and `sql/transformations.sql` (@quality); this notebook shows the evidence behind them."""),
    code(SETUP + "\nfrom src import data_quality as dq\ncon = duckdb.connect(str(db.DB_PATH), read_only=True)\nq = lambda s: con.sql(s).df()"),
    md("## 1. Zeros come in batches"),
    code("q(\"\"\"SELECT state_name, crop_year,\n          count(*) FILTER (WHERE area_ha > 0 AND production_value = 0) AS zeros, count(*) AS rows,\n          round(zeros / rows, 2) AS share\n   FROM mart.fact_readable GROUP BY ALL HAVING zeros > 50 ORDER BY zeros DESC\"\"\")"),
    md("""About 30% of all rows for Madhya Pradesh and Tamil Nadu in 2002-03 are zero, ~35% for Haryana 1999-2003 and ~16% for Rajasthan 2002-03. Mass crop failure across every crop in a state for two years didn't happen; this is **non-reporting keyed as 0**.

**Decision (C10):** a zero in a state-year where >10% of rows are zero → `zero_production_batch`, **excluded**. A scattered zero elsewhere may be a real total loss, the event an index product pays on → `zero_production`, **kept**."""),
    md("## 2. Impossible yields come in batches too"),
    code("dq.ceiling_batches(con)"),
    code("q(\"\"\"SELECT crop_year, round(median(area_ha)) AS median_area_ha, round(median(yield_t_ha), 1) AS median_yield_t_ha\n   FROM mart.fact_readable WHERE state_name = 'PUNJAB' AND crop_name = 'Sugarcane' AND crop_year BETWEEN 2009 AND 2013\n   GROUP BY 1 ORDER BY 1\"\"\")"),
    md("""Punjab sugarcane 2011: area ~3 ha instead of ~3,000, production normal → area was published in **thousand hectares** that year (×1000 gives 73.7 t/ha, between 2010 and 2012).

**Decision (C11, C12):** exclude, do **not** auto-correct. ×1000 is very likely right, but it is a guess, and a silent guess in a pricing dataset is worse than a gap. The fix is a partner query, then a correction recorded in code. Karnataka peas & beans is different: consistently 6-9 t/ha every year → a definition difference (green pods), also excluded but for a different reason."""),
    md("## 3. High vs low outliers are treated differently"),
    code("q(\"\"\"SELECT unnest(dq_flags) AS flag, count(*) AS rows FROM mart.fact_dq\n   WHERE list_has_any(dq_flags, ['yield_high_vs_history', 'yield_low_vs_history']) GROUP BY 1\"\"\")"),
    md("A yield 5× above its own district history is not credible → excluded. A yield 5× *below* may be a drought, exactly what the product must price → **kept and flagged**. Removing low outliers would make the series look safer than it is and underprice the product."),
    md("## 4. All checks"),
    code("results = q('SELECT * FROM dq.check_results')\nresults"),
    code("dq.flag_counts(con)"),
    code("q(\"\"\"SELECT count(*) AS fact_rows, count(*) FILTER (WHERE is_pricing_eligible) AS eligible,\n          round(100 * eligible / fact_rows, 1) AS pct_eligible FROM mart.fact_dq\"\"\")"),
    md("""## 5. Fix / flag / exclude summary

| flag | decision | why |
|---|---|---|
| aggregate_crop, zero_production_batch, yield_above_crop_max, yield_high_vs_history, negative_value | **exclude** | not real yields |
| production_missing, unit_inconsistent | **exclude** (no yield computable) | missing or unknown unit |
| zero_production, yield_low_vs_history | **flag, keep** | may be real disasters |
| whole_year_overlap, converted_from_bales | **flag, keep** | yield valid; information for users |

The full report, ending with the three issues that most distort a pricing series, is `reports/dq_report.md`."""),
],

"04_geospatial_analysis.ipynb": [
    md("""# 04 · Geospatial analysis

**Goal:** attach every crop district to a boundary polygon, compute land area properly, use it to test whether reported crop areas are plausible, and export the 2010-2014 rice-yield layer. Code: `src/geospatial.py`."""),
    code(SETUP + "\nimport geopandas as gpd\nfrom src import geospatial as geo\nfrom src.cleaning import norm_name, squash\ncon = duckdb.connect(str(db.DB_PATH), read_only=True)\nq = lambda s: con.sql(s).df()"),
    md("## 1. Boundaries"),
    code("adm1, adm2, info = geo.load_boundaries()\ninfo"),
    md("No invalid geometries; 42 multi-part districts (islands). ADM2 has no state column, so each district gets the state containing a point **inside** it (`representative_point`, unlike a centroid, is guaranteed inside). Lakshadweep needs the nearest-state fallback: the two simplified files don't overlap around its islands."),
    code("adm2[adm2.shapeName.isin(['Jagtial', 'Jhargram', 'Niwari'])][['shapeName', 'state']]"),
    md("These districts were created in 2016-2018, after the crop data ends (2015): **the boundaries are newer than the crop data.** That explains most of what follows."),
    md("## 2. Land area: equal-area projection, checked two ways"),
    code("import pandas as pd\naliases = pd.read_csv(db.REFERENCE_DIR / 'district_alias.csv')\nadm2 = geo.merge_split_districts(adm2, aliases)\narea = geo.add_land_area(adm2)\narea"),
    md("""Albers Equal Area centred on India. EPSG:4326 `.area` returns square degrees (meaningless, and a degree of longitude shrinks with latitude); Web Mercator inflates area. The cross-check computes area on the WGS84 ellipsoid with no projection at all: max difference 0.006%. The total (3.27 M km²) is just under India's official 3.287 M, which includes claimed territory; simplified coastlines lose a little."""),
    md("## 3. Matching crop districts to polygons"),
    code("print(norm_name('Bihār'), '|', squash('KANCHIPURAM'), '=', squash('Kancheepuram'))\nq('SELECT method, count(*) AS districts FROM geo.district_match GROUP BY 1 ORDER BY 2 DESC')"),
    md("Tiers, strictest first: exact name → transliteration variants → fuzzy within the same state (score ≥ 0.85 **and** 0.05 ahead of the runner-up) → hand-reviewed alias. The runner-up rule is what stops KOREA matching Korba (0.80); the alias file maps it to Koriya."),
    code("q(\"SELECT state_name, district_name, boundary_name, score FROM geo.district_match WHERE method = 'fuzzy' ORDER BY score\")"),
    md("Every fuzzy match above was checked by eye. Automatic matching reaches **93.9%**; the remaining 40 districts are resolved in `data/reference/district_alias.csv`, each with a reason."),
    code("u = pd.read_csv(ROOT / 'reports/unmatched_districts.csv')\nu.groupby(['reason']).size()"),
    code("u[['state_name', 'district_name', 'reason', 'best_candidate', 'status']].head(12)"),
    md("## 4. Are reported crop areas plausible?"),
    code("q(\"SELECT band, count(*) AS district_years FROM geo.area_plausibility GROUP BY 1 ORDER BY 1\")"),
    code("q(\"SELECT shapeName, count(*) AS years_over_2x, round(median(ratio), 2) AS median_ratio FROM geo.area_plausibility WHERE ratio > 2 GROUP BY 1 ORDER BY 2 DESC LIMIT 10\")"),
    md("""Gross cropped area can exceed land area through double cropping (India averages ~1.4 harvests per field, Punjab ~1.9), so only >2× is implausible. **91% of the implausible district-years belong to districts that later lost territory to new ones** (Firozpur → Fazilka 2011, Karimnagar and Mahbubnagar → 2016, ...). The crop data describes the old, larger district; the polygon is today's. Name matching said 100%; only the area check revealed this. Yields are unaffected; area-based uses need a district lineage table (LGD)."""),
    md("## 5. Rice yield layer, 2010-2014"),
    code("layer = gpd.read_file(ROOT / 'outputs/district_yields.gpkg', layer='rice_yield_2010_2014')\nprint(layer.shape)\nlayer.rice_yield_t_ha.describe()"),
    code("from IPython.display import Image\nImage(filename=str(ROOT / 'outputs/rice_yield_map.png'), width=650)"),
    md("Area-weighted (total production / total area across seasons and years) so a small Summer crop doesn't weigh as much as the main Kharif crop; pricing-eligible rows only. Punjab, Andhra Pradesh and Tamil Nadu stand out high; the hatched areas have no eligible rice rows in 2010-2014 (or, in Telangana, are post-2015 districts whose data sits with the parent)."),
],
}


def main():
    for name, cells in NOTEBOOKS.items():
        nb = nbf.v4.new_notebook()
        nb.cells = cells
        nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
        NotebookClient(nb, timeout=300, kernel_name="python3", resources={"metadata": {"path": str(HERE)}}).execute()
        nbf.write(nb, HERE / name)
        print("executed", name)


if __name__ == "__main__":
    main()
