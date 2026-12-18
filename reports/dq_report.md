# Data quality report

Generated 2026-12-16 by `run_pipeline.py`. Source `crop_production.csv` (sha256 `5b2637058ca4…`), 246,091 rows.

**Severity:** *block* stops the run and publishes nothing; *warn* continues and handles the rows by the action. **Action:** *fix* = corrected in code, *flag* = kept and tagged in `mart.fact_dq.dq_flags`, *exclude* = kept for audit but not in `mart.yield_series` (pricing).

## Outcome

- raw rows: **246,091**
- fact rows: **246,091**
- pricing-eligible rows: **234,762**
- states: **33**
- districts: **652**
- crops: **124**

## Checks

| id | check | category | severity | result | failing rows | % of rows | action |
|---|---|---|---|---|---|---|---|
| C01 | raw_not_empty | completeness | block | pass | 0 | 0.00% | none |
| C02 | key_fields_present | completeness | block | pass | 0 | 0.00% | none |
| C04 | unique_natural_key | uniqueness | block | pass | 0 | 0.00% | none |
| C05 | season_known | valid_values | block | pass | 0 | 0.00% | none |
| C06 | crop_in_reference | valid_values | block | pass | 0 | 0.00% | none |
| C03 | production_present | completeness | warn | warn | 3,730 | 1.52% | flag |
| C07 | non_negative | valid_values | warn | pass | 0 | 0.00% | exclude |
| C08 | unit_is_tonnes | valid_values | warn | warn | 9,763 | 3.97% | fix |
| C09 | whole_year_vs_seasonal | consistency | warn | warn | 792 | 0.32% | flag |
| C10 | zero_production_batches | consistency | warn | warn | 3,097 | 1.26% | exclude |
| C11 | yield_below_crop_max | plausibility | warn | warn | 1,410 | 0.57% | exclude |
| C12 | yield_vs_district_history | plausibility | warn | warn | 1,888 | 0.77% | exclude high / flag low |
| P01 | every_raw_row_in_fact | completeness | block | pass | 0 | 0.00% | none |
| P02 | fact_dq_one_to_one | uniqueness | block | pass | 0 | 0.00% | none |
| P03 | eligible_yield_valid | valid_values | block | pass | 0 | 0.00% | none |
| G01 | district_match_rate | consistency | block | pass | 0 |  | none |
| G02 | crop_area_within_land_area | plausibility | warn | warn | 137 | 1.39% | flag |

## Quality flags on the fact table

| flag | rows |
|---|---|
| converted_from_bales | 7580 |
| production_missing | 3730 |
| zero_production_batch | 3097 |
| unit_inconsistent | 1985 |
| yield_low_vs_history | 1452 |
| yield_above_crop_max | 1410 |
| aggregate_crop | 880 |
| whole_year_overlap | 792 |
| yield_high_vs_history | 436 |
| zero_production | 426 |

### Rows over the crop ceiling, grouped by batch (C11)

Errors come in whole state-crop-year batches, which points to the partner's export, not to single typos.

| state_name | crop_name | crop_year | rows_over_ceiling | median_area_ha | median_yield_t_ha |
|---|---|---|---|---|---|
| KARNATAKA | Peas & beans (Pulses) | 2010 | 49 | 59.00 | 8.40 |
| KARNATAKA | Peas & beans (Pulses) | 2011 | 48 | 55.00 | 8.90 |
| KARNATAKA | Peas & beans (Pulses) | 2005 | 39 | 34.00 | 6.10 |
| KARNATAKA | Peas & beans (Pulses) | 1998 | 35 | 28.00 | 9.20 |
| TAMIL NADU | Sugarcane | 1997 | 27 | 6,826.00 | 1,077.80 |
| TAMIL NADU | Guar seed | 1999 | 27 | 8,926.00 | 10.40 |
| UTTAR PRADESH | Tobacco | 2003 | 24 | 24.00 | 7.40 |
| UTTAR PRADESH | Tobacco | 1998 | 24 | 120.00 | 6.30 |
| MAHARASHTRA | Cotton(lint) | 1997 | 23 | 829.00 | 10.00 |
| UTTAR PRADESH | Tobacco | 2001 | 22 | 49.00 | 6.30 |

## Geospatial (Part C)

Boundaries: geoBoundaries IND, simplified: 36 states/UTs, 735 districts,
0 invalid geometries, 42 multi-part districts (islands).
The boundaries are newer than the crop data (they include districts created in 2016-2018).
State assigned by a point inside each district; by nearest state for: Lakshadweep
(the two simplified files don't overlap around its islands).

### Match rate

- Automatic (names only): **612 of 652 districts (93.9%)**
- With the hand-reviewed alias table `data/reference/district_alias.csv`: **652 of 652 (100.0%)**, covering 246,091 crop rows

| method | districts |
|---|---|
| exact | 561 |
| alias | 40 |
| fuzzy | 24 |
| transliteration | 24 |
| exact_other_state | 3 |

Failures, each with reason, status and resolution in `reports/unmatched_districts.csv`:

| reason | districts |
|---|---|
| renamed_or_new_district | 25 |
| near_miss_spelling | 15 |
| territory_changed_after_data | 6 |

### Land area

Albers Equal Area projection centred on India, in hectares. Sum of districts 3,273,574 km²
(official ≈ 3,287,000 km², which includes claimed territory; simplified coastlines lose a little).
Independent check against geodesic area on the WGS84 ellipsoid: max difference 0.0062%.

### Is reported crop area plausible?

Gross crop area per district-year (aggregate crops and duplicate Whole Year rows removed) / land area.
Double cropping makes ratios above 1 possible; above 2 is not.

| band | district-years |
|---|---|
| <=1 normal | 7561 |
| 1-2 multiple cropping | 2141 |
| >2 implausible | 137 |

Highest district-years:

| shapeName | state | crop_year | gross_crop_area_ha | land_area_ha | ratio |
|---|---|---|---|---|---|
| Mahe | Puducherry | 2000 | 14,858.00 | 900.99 | 16.49 |
| Firozpur | Punjab | 1997 | 875,600.00 | 204,237.63 | 4.29 |
| Firozpur | Punjab | 2011 | 822,000.00 | 204,237.63 | 4.02 |
| Firozpur | Punjab | 1999 | 811,500.00 | 204,237.63 | 3.97 |
| Firozpur | Punjab | 2009 | 808,325.00 | 204,237.63 | 3.96 |
| Karimnagar | Telangāna | 2013 | 840,870.00 | 212,506.70 | 3.96 |
| Firozpur | Punjab | 2008 | 801,825.00 | 204,237.63 | 3.93 |
| Firozpur | Punjab | 2007 | 801,195.00 | 204,237.63 | 3.92 |

**What this shows.** Of 137 district-years above 2x, **125 (91%) belong to
districts that lost territory to a new district during or after 1997-2015**:

| shapeName | years > 2x | lost territory to |
|---|---|---|
| Mahabubnagar | 17 | Wanaparthy, Nagarkurnool, Jogulamba Gadwal (2016) |
| Karimnagar | 16 | Jagtial, Peddapalli, Rajanna Sircilla (2016) |
| Firozpur | 15 | Fazilka (2011) |
| Faridabad | 11 | Palwal (2008) |
| Durg | 11 | Balod, Bemetara (2012) |
| Raipur | 11 | Baloda Bazar, Gariaband (2012) |
| Amritsar | 9 | Tarn Taran (2006) |
| Sangrur | 9 | Barnala (2006) |
| Moradabad | 8 | Sambhal (2011) |
| Gurgaon | 6 | Mewat/Nuh (2005) |
| Warangal (R) + Warangal (U) | 6 | Jangaon, Jayashankar, Mahabubabad (2016) |
| Shajapur | 4 | Agar Malwa (2013) |
| Medak | 2 | Siddipet, Sangareddy (2016) |

The crop figures describe the old, larger district; the polygon is today's smaller one. That is a boundary-vintage
problem, not bad crop data, and name matching (100%) could not reveal it. Yields are unaffected (a ratio needs no
polygon); area-based uses of these districts need an LGD lineage table. The remaining 12 are single
years in other districts plus tiny UT enclaves (Mahe, Karaikal), whose simplified polygons lose much of their area.

### Rice yield layer

`outputs/district_yields.gpkg`, layer `rice_yield_2010_2014`: one feature per polygon, 575
with a rice yield (area-weighted: total production / total area across seasons and years, pricing-eligible rows only).
Map: `outputs/rice_yield_map.png`.

## Check details

### C01 raw_not_empty: pass, 0 failing

- **Rule:** The delivery has at least one data row.
- **Severity:** block
- **Action:** none. An empty file is a failed delivery, not a dataset.

### C02 key_fields_present: pass, 0 failing

- **Rule:** State, district, season and crop are present and Crop_Year is a year in 1997-2015.
- **Severity:** block
- **Action:** none. A row without its key can't be placed in any series. Any such row means a broken export, so the whole delivery goes back to the partner.

### C04 unique_natural_key: pass, 0 failing

- **Rule:** One row per state, district, year, season and crop.
- **Severity:** block
- **Action:** none. Duplicates either double count or contradict each other, and there is no basis for choosing between them. The fact table's primary key would also reject them.

### C05 season_known: pass, 0 failing

- **Rule:** Season is one of the six in ref.season.
- **Severity:** block
- **Action:** none. A new season label changes what a series means (it could overlap existing ones); a person must map it in sql/schema.sql first.

### C06 crop_in_reference: pass, 0 failing

- **Rule:** Every crop has a row in data/reference/crop_reference.csv.
- **Severity:** block
- **Action:** none. Without its unit, tonne conversion and ceiling a crop can't get a yield. A new crop is added to the reference file deliberately, not guessed.

### C03 production_present: warn, 3,730 failing

- **Rule:** Production is reported.
- **Severity:** warn
- **Action:** flag. Missing is not zero: treating it as 0 would invent crop failures. Kept, with no yield, so it drops out of the series instead of pulling it down.

Examples:

| state_name | district_name | crop_name | season_code | crop_year | area_ha | production_value | production_unit | yield_t_ha | source_line |
|---|---|---|---|---|---|---|---|---|---|
| MADHYA PRADESH | SIDHI | Sunflower | KHARIF | 2004 | 1.00 |  | tonnes |  | 122883 |
| MADHYA PRADESH | SIDHI | Cotton(lint) | KHARIF | 2005 | 1.00 |  | bales_170kg |  | 122900 |
| MADHYA PRADESH | SIDHI | Other Rabi pulses | RABI | 2006 | 1.00 |  | tonnes |  | 122942 |
| MADHYA PRADESH | SIDHI | Ragi | KHARIF | 2007 | 2.00 |  | tonnes |  | 122962 |
| MADHYA PRADESH | SIDHI | Cowpea(Lobia) | RABI | 2009 | 1.00 |  | tonnes |  | 123018 |

### C07 non_negative: pass, 0 failing

- **Rule:** Area and production are not negative.
- **Severity:** warn
- **Action:** exclude. Physically impossible.

### C08 unit_is_tonnes: warn, 9,763 failing

- **Rule:** Production is in tonnes.
- **Severity:** warn
- **Action:** fix. Cotton(lint) is published in bales of 170 kg and Jute/Mesta in bales of 180 kg (their median 'yields' of 1.4 and 9.3 per ha only make sense as bales); converted to tonnes. Coconut is in nuts in some states and other units in others (state medians ~3 to ~11,000 per ha), so it gets no yield.

Examples:

| state_name | district_name | crop_name | production_unit | crop_year | production_value |
|---|---|---|---|---|---|
| MADHYA PRADESH | SIDHI | Cotton(lint) | bales_170kg | 2005 |  |
| MADHYA PRADESH | SIDHI | Jute | bales_180kg | 2006 | 1,144.00 |
| MADHYA PRADESH | SIDHI | Mesta | bales_180kg | 2006 | 57.00 |
| MADHYA PRADESH | SIDHI | Mesta | bales_180kg | 2009 | 1.00 |
| MADHYA PRADESH | SIDHI | Mesta | bales_180kg | 2010 | 2.00 |

### C09 whole_year_vs_seasonal: warn, 792 failing

- **Rule:** A district/crop/year doesn't report both a 'Whole Year' row and seasonal rows.
- **Severity:** warn
- **Action:** flag. Each season is its own yield series, so yields are fine. But summing area across seasons would double count, so the Whole Year row is left out of area totals (Part C).

Examples:

| state_name | district_name | crop_name | season_code | crop_year | area_ha | production_value | production_unit | yield_t_ha | source_line |
|---|---|---|---|---|---|---|---|---|---|
| MAHARASHTRA | AHMEDNAGAR | Sugarcane | KHARIF | 2008 | 77,500.00 | 5,564,800.00 | tonnes | 71.80 | 125526 |
| MAHARASHTRA | AHMEDNAGAR | Sugarcane | WHOLE_YEAR | 2008 | 77,500.00 | 5,564,800.00 | tonnes | 71.80 | 125538 |
| MAHARASHTRA | AKOLA | Sugarcane | KHARIF | 2008 | 200.00 | 9,000.00 | tonnes | 45.00 | 125932 |
| MAHARASHTRA | AKOLA | Sugarcane | WHOLE_YEAR | 2008 | 200.00 | 9,000.00 | tonnes | 45.00 | 125942 |
| MAHARASHTRA | AMRAVATI | Sugarcane | KHARIF | 2008 | 800.00 | 44,500.00 | tonnes | 55.62 | 126313 |

### C10 zero_production_batches: warn, 3,097 failing

- **Rule:** Zero production on planted area isn't concentrated in a state-year (>10% of its rows).
- **Severity:** warn
- **Action:** exclude. In MP and Tamil Nadu 2002-03 (~30% of all rows), Rajasthan 2002-03 (~16%) and Haryana 1999-2003 (~35%) rows are 0: non-reporting keyed as 0, not mass crop failure. Scattered zeros elsewhere (426 rows) may be real total losses and are kept, flagged 'zero_production'.

Examples:

| state_name | district_name | crop_name | season_code | crop_year | area_ha | production_value | production_unit | yield_t_ha | source_line |
|---|---|---|---|---|---|---|---|---|---|
| MADHYA PRADESH | TIKAMGARH | Beans & Mutter(Vegetable) | WHOLE_YEAR | 2002 | 418.00 | 0.00 | tonnes | 0.00 | 123486 |
| MADHYA PRADESH | TIKAMGARH | Bhindi | WHOLE_YEAR | 2002 | 204.00 | 0.00 | tonnes | 0.00 | 123487 |
| MADHYA PRADESH | TIKAMGARH | Brinjal | WHOLE_YEAR | 2002 | 678.00 | 0.00 | tonnes | 0.00 | 123488 |
| MADHYA PRADESH | TIKAMGARH | Cabbage | WHOLE_YEAR | 2002 | 40.00 | 0.00 | tonnes | 0.00 | 123489 |
| MADHYA PRADESH | TIKAMGARH | Cauliflower | WHOLE_YEAR | 2002 | 103.00 | 0.00 | tonnes | 0.00 | 123490 |

### C11 yield_below_crop_max: warn, 1,410 failing

- **Rule:** Yield is below the crop's ceiling in crop_reference.csv.
- **Severity:** warn
- **Action:** exclude. Far above any real district yield = a unit or keying error (Punjab sugarcane 2011 has area in '000 ha: 88,000 t/ha). Left in, it raises the mean and makes losses look rarer. Excluded, not auto-corrected: the fix is a partner query.

Examples:

| state_name | district_name | crop_name | season_code | crop_year | area_ha | production_value | production_unit | yield_t_ha | source_line |
|---|---|---|---|---|---|---|---|---|---|
| PUNJAB | PATIALA | Sugarcane | WHOLE_YEAR | 2011 | 3.00 | 264,000.00 | tonnes | 88,000.00 | 163868 |
| PUNJAB | SANGRUR | Sugarcane | WHOLE_YEAR | 2011 | 2.00 | 163,000.00 | tonnes | 81,500.00 | 164318 |
| PUNJAB | LUDHIANA | Sugarcane | WHOLE_YEAR | 2011 | 2.00 | 161,000.00 | tonnes | 80,500.00 | 163005 |
| PUNJAB | FATEHGARH SAHIB | Sugarcane | WHOLE_YEAR | 2011 | 2.00 | 151,000.00 | tonnes | 75,500.00 | 161950 |
| PUNJAB | RUPNAGAR | Sugarcane | WHOLE_YEAR | 2011 | 3.00 | 224,000.00 | tonnes | 74,666.67 | 164040 |

### C12 yield_vs_district_history: warn, 1,888 failing

- **Rule:** Yield is within 5x of the median of its own district/crop/season series (5+ years).
- **Severity:** warn
- **Action:** exclude high / flag low. 5x above its own history isn't credible, so excluded. 5x below may be a real drought - exactly what an index product pays for - so kept and flagged; dropping it would underprice.

Examples:

| state_name | district_name | crop_name | season_code | crop_year | area_ha | production_value | production_unit | yield_t_ha | source_line |
|---|---|---|---|---|---|---|---|---|---|
| MADHYA PRADESH | SINGRAULI | Gram | RABI | 2012 | 14,053.00 | 47,722.00 | tonnes | 3.40 | 123314 |
| ANDHRA PRADESH | ANANTAPUR | Safflower | RABI | 2012 | 20.00 | 33.00 | tonnes | 1.65 | 849 |
| ANDHRA PRADESH | GUNTUR | Jowar | KHARIF | 2003 | 9,610.00 | 28,426.00 | tonnes | 2.96 | 2764 |
| ANDHRA PRADESH | GUNTUR | Rapeseed &Mustard | RABI | 2010 | 761.00 | 1,845.00 | tonnes | 2.42 | 3033 |
| ANDHRA PRADESH | GUNTUR | Rapeseed &Mustard | RABI | 2011 | 666.00 | 1,572.00 | tonnes | 2.36 | 3069 |

### P01 every_raw_row_in_fact: pass, 0 failing

- **Rule:** Every raw row is in the fact table.
- **Severity:** block
- **Action:** none. Rows must never vanish silently between layers.

### P02 fact_dq_one_to_one: pass, 0 failing

- **Rule:** Every fact row has exactly one quality row.
- **Severity:** block
- **Action:** none. Otherwise a row could reach pricing without being judged.

### P03 eligible_yield_valid: pass, 0 failing

- **Rule:** Every pricing-eligible yield is finite and >= 0.
- **Severity:** block
- **Action:** none. A NaN or negative yield in the pricing series is a pipeline bug.

### G01 district_match_rate: pass, 0 failing

- **Rule:** At least 90% of crop districts match a boundary polygon.
- **Severity:** block
- **Action:** none. A lower rate means the wrong boundary file or a broken state mapping.

### G02 crop_area_within_land_area: warn, 137 failing

- **Rule:** Gross reported crop area of a district-year is at most 2x its land area.
- **Severity:** warn
- **Action:** flag. Double cropping makes >1 possible (India averages ~1.4 harvests per field, Punjab ~1.9); >2 is not. Mostly districts that were split after the data was collected: see unmatched_districts.csv, reason territory_changed_after_data.

Examples:

| shapeName | state | crop_year | gross_crop_area_ha | land_area_ha | ratio |
|---|---|---|---|---|---|
| Mahe | Puducherry | 2000 | 14,858.00 | 901.00 | 16.49 |
| Firozpur | Punjab | 1997 | 875,600.00 | 204,238.00 | 4.29 |
| Firozpur | Punjab | 2011 | 822,000.00 | 204,238.00 | 4.02 |
| Firozpur | Punjab | 1999 | 811,500.00 | 204,238.00 | 3.97 |
| Firozpur | Punjab | 2009 | 808,325.00 | 204,238.00 | 3.96 |

## The three issues that would most distort a yield series for insurance pricing

An area-yield index pays when a district's yield falls below a trigger set from its history.
So the most damaging errors are the ones that move the *low end* of the series or the *mean* it is
measured against.

**1. Zeros that are really missing data (3,097 rows).**
In Madhya Pradesh and Tamil Nadu (2002-03, ~30% of all rows), Rajasthan (2002-03, ~16%) and Haryana (1999-2003, ~35%) rows report 0
production on planted area. That is non-reporting keyed as 0, not mass crop failure. Left in, each
looks like a total loss, so the product would appear to pay out far more often than it would in
reality and be mispriced. This ranks first because it hits exactly the tail that triggers payouts.
*Excluded* (rule C10); the 426 scattered zeros elsewhere are kept and flagged
because they may be real losses.

**2. Unit and scale errors in whole state-crop-year batches (1,410 rows above the crop
ceiling, plus 268 more caught only by the district-history check).**
Punjab sugarcane 2011 reports area in thousand hectares (88,000 t/ha); Tamil Nadu sugarcane 1997 and
Maharashtra cotton 1997 are scaled wrong for every district. A few huge values raise the mean and the
variance, so a trigger set from that mean is wrong for every district in the batch. *Excluded*
(C11, C12), not auto-corrected: the right fix is a partner query, then a recorded correction.

**3. Units that differ between crops and states but look comparable.**
Cotton and jute are published in bales, coconut in nuts in some states and other units in others,
Rice and Paddy are separate crops (paddy is unmilled, ~1.5x heavier). Every number then reads as
"tonnes per hectare", so the error is silent: comparing districts or mixing rice with paddy gives
wrong yields with no visible sign. *Fixed* by converting bales to tonnes (7,580 rows),
keeping Rice and Paddy apart, and giving coconut no yield (1,985 rows).

Missing production (3,730 rows) is the largest single count but less dangerous: it is
NULL, so it drops out of the series instead of pulling it in one direction.
