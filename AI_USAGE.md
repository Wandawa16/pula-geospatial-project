# AI usage

<!-- Draft. Check every line against what you actually did, and add your own verification
     steps in your own words before submitting. -->

**Tool:** Claude (Anthropic), in one long chat. I used it as a pair programmer and worked through the assignment step by step. Claude drafted code and analysis. I ran each step myself in Jupyter on my own copy of the data, compared the numbers, and sent back the outputs and errors. The project was then restructured into this layout with Claude's help.

## Part A: ingest and model

- **Asked:** profile the raw CSV, then build a raw layer (text, unchanged), a clean layer, a fact table with an enforced primary key, a yield column, and an idempotent rebuild.
- **Kept:** loading raw as text (`dtype=str, keep_default_na=False`); `TRY_CAST` and NULL-not-zero handling; hashed surrogate keys; drop-and-rebuild for idempotency.
- **Changed / decided myself:** _(e.g. the final table layout, keeping the quality flags in a separate `fact_dq` table)_
- **How I checked it:**
  - Row counts at each layer (246,091 raw = clean = fact).
  - 33 states and 652 districts (646 names plus 6 shared by two states).
  - Tried inserting a duplicate key and confirmed the database rejects it.
  - Ran the pipeline twice and compared hashes of every table (all identical).
  - Checked median yields against known values for India (rice about 1.9 t/ha, cotton lint about 0.23 t/ha after converting bales).

## Part B: data quality

- **Asked:** design the checks and the fix/flag/exclude rules; write the report.
- **Kept:** the "a check is a query returning failing rows" design; excluding high outliers but keeping low ones (possible droughts).
- **Found by investigating together:**
  - Zero-production batches by state-year (MP and Tamil Nadu 2002–03, Haryana).
  - Bale units for cotton and jute.
  - Inconsistent coconut units.
  - Batch unit errors such as Punjab sugarcane 2011 (area in thousand ha). I spotted that one in the C11 examples; we then grouped all ceiling breaches by state-crop-year.
- **Changed / rejected:** decided *not* to auto-correct Punjab's area (×1000) even though it is probably right: it should go back to the partner. _(add your own)_
- **How I checked it:**
  - Every check count from my notebook matched the pipeline (e.g. C08 = 9,763 = coconut + cotton + jute + mesta + jute & mesta).
  - Looked at the example rows for each check.
  - Read the Punjab sugarcane series year by year.
- **Errors fixed along the way:** the report table writer failed on pandas 3, where `astype(str)` leaves missing values as NaN; fixed by converting each cell explicitly.

## Part C: geospatial

- **Asked:** match districts to polygons, report the match rate, compute land area in an equal-area projection, check crop-area plausibility, export the rice layer and map.
- **Kept:**
  - Tiered matching: exact, then spelling variants, then a fuzzy score within the same state that must be clearly ahead of the runner-up, then reviewed aliases.
  - Albers equal-area projection, cross-checked against geodesic area.
- **Checked by hand:**
  - All 24 fuzzy and 24 transliteration matches.
  - All 40 alias entries in `data/reference/district_alias.csv` (e.g. KOREA must map to Koriya; a plain fuzzy match would have picked Korba).
- **Bugs caught during review and testing:**
  - Lakshadweep got no state, because the two simplified files don't overlap around its islands; added a nearest-state fallback.
  - `dissolve()` kept the first child's land area when merging split districts, which the plausibility check exposed through Warangal; area is now computed after the merge.
  - The "same name in another state" fallback could match Himachal's BILASPUR to Chhattisgarh's; a test caught it, and the name must now be unique on both sides.
- **How I checked it:**
  - Total area 3.27 M km² against India's official 3.287 M.
  - Projected vs geodesic area: max difference 0.006%.
  - Looked at the map for obvious errors.
  - _(add: e.g. compared a few district areas with official figures)_
  - **The district split years in the report** (e.g. Fazilka 2011, Telangana 2016) came from Claude. _I verified: (list which)_

## Part D: design

- **Asked:** a first draft of `DESIGN.md` (Dagster, partitions, corrections, check placement, AWS layout, costs, monitoring).
- **Changed:**
  - Aligned it with my actual checks and the `fact_dq` design.
  - Added the batch rule that came out of Part B.
  - _(add your edits)_
- **Note:** the cost figures are rough order-of-magnitude estimates, not quotes.

## Tests, README, structure

- **Drafted with Claude:** the tests, the README and the restructuring into `src/`.
- **What the tests caught:** three real bugs during the restructure (the BILASPUR fallback above, and two errors in how a blocked first run rolled back).
- **How I checked it:** I ran `pytest` and `python run_pipeline.py` from a clean checkout. _(confirm once you have)_
