-- Schema: layers, helper macros, lookup tables and the model tables with their keys.
-- Rebuilt on every run (drop + create), which is what makes reruns idempotent.
--
--   raw   the partner file exactly as delivered (all text)      -> src/ingestion.py
--   ref   our reference data (crops, seasons)                   -> data/reference/*.csv
--   clean typed and tidied, one row per raw row                 -> transformations.sql  @clean
--   mart  dimensions, fact, quality flags, pricing view         -> transformations.sql  @model, @quality
--   dq    check results of the latest run                       -> src/data_quality.py
--   geo   district matching and area checks                     -> src/geospatial.py

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS ref;
CREATE SCHEMA IF NOT EXISTS clean;
CREATE SCHEMA IF NOT EXISTS mart;
CREATE SCHEMA IF NOT EXISTS dq;
CREATE SCHEMA IF NOT EXISTS geo;
CREATE SCHEMA IF NOT EXISTS meta;

-- Tidy a name used as a join key: squeeze repeated spaces, trim, upper-case.
-- "Kharif     " -> "KHARIF", "Telangana " -> "TELANGANA"
CREATE OR REPLACE MACRO clean.norm_name(s) AS
    upper(trim(regexp_replace(coalesce(s, ''), '\s+', ' ', 'g')));

-- Text -> number. Empty and NaN-like markers become NULL (missing), never 0.
CREATE OR REPLACE MACRO clean.to_number(s) AS
    CASE WHEN lower(trim(coalesce(s, ''))) IN ('', 'nan', 'na', 'n/a', 'null', '-') THEN NULL
         ELSE TRY_CAST(replace(trim(s), ',', '') AS DOUBLE) END;

-- Seasons are few and fixed, so they are defined here rather than in a file.
CREATE OR REPLACE TABLE ref.season AS
SELECT * FROM (VALUES
    ('KHARIF',     'KHARIF',     false),
    ('RABI',       'RABI',       false),
    ('AUTUMN',     'AUTUMN',     false),
    ('SUMMER',     'SUMMER',     false),
    ('WINTER',     'WINTER',     false),
    ('WHOLE YEAR', 'WHOLE_YEAR', true)
) t(season, season_code, is_full_year);

-- Model tables. Drop in dependency order: the fact references the dimensions.
DROP VIEW  IF EXISTS mart.yield_series;
DROP VIEW  IF EXISTS mart.fact_readable;
DROP TABLE IF EXISTS mart.fact_dq;
DROP TABLE IF EXISTS mart.fact_crop_production;
DROP TABLE IF EXISTS mart.dim_district;
DROP TABLE IF EXISTS mart.dim_state;
DROP TABLE IF EXISTS mart.dim_crop;

-- IDs are hashes of the natural key: the same district gets the same ID on every
-- run and in every future delivery (a counter could shift when rows are added).
CREATE TABLE mart.dim_state (
    state_id   VARCHAR PRIMARY KEY,
    state_name VARCHAR NOT NULL UNIQUE
);

CREATE TABLE mart.dim_district (
    district_id   VARCHAR PRIMARY KEY,
    state_id      VARCHAR NOT NULL REFERENCES mart.dim_state (state_id),
    district_name VARCHAR NOT NULL,
    UNIQUE (state_id, district_name)       -- BILASPUR exists in two states: two districts
);

CREATE TABLE mart.dim_crop (
    crop_id                  VARCHAR PRIMARY KEY,
    crop_name                VARCHAR NOT NULL UNIQUE,
    crop_group               VARCHAR,
    production_unit          VARCHAR NOT NULL,   -- unit of the published Production figure
    to_tonnes_factor         DOUBLE,             -- NULL = no defensible conversion (Coconut)
    is_aggregate             BOOLEAN NOT NULL,   -- 'Total foodgrain' etc. = sum of other crops
    max_plausible_yield_t_ha DOUBLE              -- ceiling used by check C11
);

-- Grain: one row per district, year, season and crop.
CREATE TABLE mart.fact_crop_production (
    district_id      VARCHAR  NOT NULL REFERENCES mart.dim_district (district_id),
    crop_year        SMALLINT NOT NULL,
    season_code      VARCHAR  NOT NULL,
    crop_id          VARCHAR  NOT NULL REFERENCES mart.dim_crop (crop_id),
    area_ha          DOUBLE,              -- hectares, as published
    production_value DOUBLE,              -- as published, in dim_crop.production_unit
    production_t     DOUBLE,              -- tonnes (bales converted; NULL if no conversion)
    yield_t_ha       DOUBLE,              -- tonnes per hectare = production_t / area_ha
    source_line      INTEGER  NOT NULL,   -- line in the delivered CSV, for tracing
    PRIMARY KEY (district_id, crop_year, season_code, crop_id)
);
COMMENT ON COLUMN mart.fact_crop_production.yield_t_ha IS
    'Yield in tonnes per hectare. NULL when area is 0, production is missing, or the crop has no tonne conversion.';

-- Our quality judgements, 1:1 with the fact. The fact keeps exactly what the partner
-- published; flags live here so a rule change re-runs only this table.
CREATE TABLE mart.fact_dq (
    district_id         VARCHAR  NOT NULL,
    crop_year           SMALLINT NOT NULL,
    season_code         VARCHAR  NOT NULL,
    crop_id             VARCHAR  NOT NULL,
    dq_flags            VARCHAR[] NOT NULL,
    is_pricing_eligible BOOLEAN  NOT NULL,
    PRIMARY KEY (district_id, crop_year, season_code, crop_id)
);
