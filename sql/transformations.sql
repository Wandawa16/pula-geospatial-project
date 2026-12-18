-- Transformations, run in three steps by src/ (each "-- @step" block is executed separately).
-- Tables they create are defined in schema.sql except clean.crop_production (rebuilt here).

-- @step clean ------------------------------------------------------------------------
-- One row per raw row, typed and tidied. Nothing is dropped here, so every later
-- exclusion has a named reason and can be counted.
CREATE OR REPLACE TABLE clean.crop_production AS
SELECT r._source_line,
       clean.norm_name(r.State_Name)                    AS state_name,
       clean.norm_name(r.District_Name)                 AS district_name,
       TRY_CAST(trim(r.Crop_Year) AS INTEGER)           AS crop_year,
       clean.norm_name(r.Season)                        AS season,
       -- crop keeps its published spelling (tidied): data/reference/crop_reference.csv keys on it
       trim(regexp_replace(r.Crop, '\s+', ' ', 'g'))    AS crop_name,
       clean.to_number(r.Area)                          AS area_ha,
       clean.to_number(r.Production)                    AS production_value
FROM raw.crop_production r
ORDER BY r._source_line;

-- @step model ------------------------------------------------------------------------
INSERT INTO mart.dim_state
SELECT DISTINCT substr(md5(state_name), 1, 16), state_name
FROM clean.crop_production;

INSERT INTO mart.dim_district
SELECT DISTINCT substr(md5(state_name || '|' || district_name), 1, 16),
                substr(md5(state_name), 1, 16),
                district_name
FROM clean.crop_production;

INSERT INTO mart.dim_crop
SELECT substr(md5(crop_name), 1, 16), crop_name, crop_group, production_unit,
       to_tonnes_factor, is_aggregate, max_plausible_yield_t_ha
FROM ref.crop;

INSERT INTO mart.fact_crop_production
SELECT substr(md5(c.state_name || '|' || c.district_name), 1, 16),
       c.crop_year,
       s.season_code,
       k.crop_id,
       c.area_ha,
       c.production_value,
       c.production_value * k.to_tonnes_factor                         AS production_t,
       -- NULL, not 0, when there is no area: a 0 would look like a total crop failure
       CASE WHEN c.area_ha > 0
            THEN c.production_value * k.to_tonnes_factor / c.area_ha END AS yield_t_ha,
       c._source_line
FROM clean.crop_production c
JOIN ref.season s     USING (season)
JOIN mart.dim_crop k  USING (crop_name);

-- Names instead of hash IDs, for checks, reports and people.
CREATE OR REPLACE VIEW mart.fact_readable AS
SELECT s.state_name, d.district_name, k.crop_name, f.season_code, f.crop_year,
       f.area_ha, f.production_value, k.production_unit, f.production_t, f.yield_t_ha,
       f.source_line, k.is_aggregate, k.max_plausible_yield_t_ha, f.district_id, f.crop_id
FROM mart.fact_crop_production f
JOIN mart.dim_district d USING (district_id)
JOIN mart.dim_state s    USING (state_id)
JOIN mart.dim_crop k     USING (crop_id);

-- @step quality ----------------------------------------------------------------------
-- Part B decisions as flags. EXCLUDE flags remove a row from pricing; FLAG-only flags
-- keep it and tell the reader something.
INSERT INTO mart.fact_dq
WITH f AS (SELECT * FROM mart.fact_readable),
zero_batch AS (     -- state-years where >10% of rows are 0: non-reporting keyed as 0 (C10)
    SELECT state_name, crop_year FROM f GROUP BY ALL
    HAVING avg(CASE WHEN area_ha > 0 AND production_value = 0 THEN 1 ELSE 0 END) > 0.10
),
overlap AS (        -- district/crop/year with both Whole Year and seasonal rows (C09)
    SELECT district_id, crop_id, crop_year FROM f GROUP BY ALL
    HAVING bool_or(season_code = 'WHOLE_YEAR') AND bool_or(season_code <> 'WHOLE_YEAR')
),
hist AS (           -- each yield vs the median of its own district/crop/season series (C12)
    SELECT *,
           exp(median(CASE WHEN yield_t_ha > 0 THEN ln(yield_t_ha) END) OVER w) AS median_yield,
           count(CASE WHEN yield_t_ha > 0 THEN 1 END) OVER w                   AS n_years
    FROM f WINDOW w AS (PARTITION BY district_id, crop_id, season_code)
),
flagged AS (
    SELECT h.district_id, h.crop_year, h.season_code, h.crop_id, h.yield_t_ha,
           list_filter([
               CASE WHEN production_value IS NULL THEN 'production_missing' END,
               CASE WHEN area_ha < 0 OR production_value < 0 THEN 'negative_value' END,
               CASE WHEN production_unit LIKE 'bales%' AND yield_t_ha IS NOT NULL THEN 'converted_from_bales' END,
               CASE WHEN production_unit = 'nuts_mixed' THEN 'unit_inconsistent' END,
               CASE WHEN is_aggregate THEN 'aggregate_crop' END,
               CASE WHEN o.crop_id IS NOT NULL THEN 'whole_year_overlap' END,
               CASE WHEN area_ha > 0 AND production_value = 0 AND zb.state_name IS NULL     THEN 'zero_production' END,
               CASE WHEN area_ha > 0 AND production_value = 0 AND zb.state_name IS NOT NULL THEN 'zero_production_batch' END,
               CASE WHEN yield_t_ha > max_plausible_yield_t_ha THEN 'yield_above_crop_max' END,
               CASE WHEN n_years >= 5 AND yield_t_ha > 5 * median_yield THEN 'yield_high_vs_history' END,
               CASE WHEN n_years >= 5 AND yield_t_ha > 0 AND yield_t_ha < median_yield / 5 THEN 'yield_low_vs_history' END
           ], lambda x: x IS NOT NULL) AS dq_flags
    FROM hist h
    LEFT JOIN overlap o     USING (district_id, crop_id, crop_year)
    LEFT JOIN zero_batch zb USING (state_name, crop_year)
)
SELECT district_id, crop_year, season_code, crop_id, dq_flags,
       -- eligible = has a yield and carries none of the EXCLUDE flags
       yield_t_ha IS NOT NULL
       AND NOT list_has_any(dq_flags, ['aggregate_crop', 'zero_production_batch', 'negative_value',
                                       'yield_above_crop_max', 'yield_high_vs_history'])
FROM flagged;

-- What the pricing team reads.
CREATE OR REPLACE VIEW mart.yield_series AS
SELECT r.state_name, r.district_name, r.crop_name, r.season_code, r.crop_year,
       r.area_ha, r.production_t, r.yield_t_ha, q.dq_flags
FROM mart.fact_readable r
JOIN mart.fact_dq q USING (district_id, crop_year, season_code, crop_id)
WHERE q.is_pricing_eligible;
