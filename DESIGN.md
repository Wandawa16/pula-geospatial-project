# Production design

**Context.** Several partners deliver new country data each month. The pricing team reads a district × crop × season yield series. Volumes are small (tens of MB per delivery, millions of rows in total), so the design favours correctness, traceability and low running cost over scale.

```mermaid
flowchart LR
  P1[Partner A<br/>SFTP / email] --> L
  P2[Partner B<br/>API] --> L
  L[(S3 landing<br/>immutable, as delivered<br/>country/partner/delivery_date)] -->|sensor: new object| D
  subgraph D[Dagster: one asset graph, partitioned by country x partner x month]
    R[raw<br/>text, + file hash] --> C[clean<br/>typed, tidy] --> Q1{pre-model<br/>checks}
    Q1 -->|pass/warn| M[model<br/>dims + fact<br/>staging snapshot] --> Q2{post-model<br/>+ geo checks}
    Q2 -->|pass/warn| PUB[publish<br/>swap snapshot]
    Q1 -->|block| X[quarantine + alert]
    Q2 -->|block| X
  end
  PUB --> W[(S3 Iceberg tables<br/>raw / clean / mart / dq)]
  W --> A[Athena / DuckDB<br/>pricing notebooks, BI]
  D --> N[Slack + email alerts<br/>changelog table]
  N --> A
```

## Orchestration: Dagster

I would use **Dagster**, with assets partitioned by `country × partner × delivery_month`.
- The pipeline *is* a set of tables (raw → clean → mart), and Dagster's asset model matches that one to one. Lineage, partition status ("which months for Kenya/partner B are stale?") and backfills come for free in the UI.
- Asset checks are a first-class concept, so the 12 checks from Part B (C01–C12) port directly, keeping their block/warn severity.
- A **sensor** on the S3 landing prefix starts a run when a delivery arrives. A monthly **schedule** acts as a backstop and raises an alert if an expected partner delivery has not arrived by day N.
- Why not cron: no retries, lineage or backfill UI. Why not Airflow: it schedules tasks, not datasets, which makes partitions and backfills more manual. Prefect would also work; Dagster wins on assets and checks.

Each stage of `src/pipeline.py` (raw, clean, model, quality, geo) becomes one Dagster asset; each `Check` in `src/data_quality.py` becomes an asset check with the same severity. Running it on ECS Fargate with a small RDS Postgres for run metadata is enough. Dagster+ Serverless is the zero-ops alternative.

## Reruns, backfills, late and corrected data

- **Landing is immutable.** Every delivery is stored as delivered, under `s3://pula-landing/{country}/{partner}/{delivery_date}/`, and its SHA-256 is recorded. Nothing is overwritten, so any past output can be rebuilt.
- **Idempotent partitions.** Each run recomputes one partition completely and replaces it (Iceberg `overwrite` by partition, the same full-refresh-and-replace used locally). Rerunning gives the same result, and the fact primary key makes a duplicate a hard failure.
- **Corrections** arrive as a new delivery for the same partition. The newer delivery wins per natural key (`district, year, season, crop`), and the superseded row is kept in a `fact_history` table (SCD type 2: `valid_from`, `valid_to`, `source_sha256`). Pricing can therefore reproduce exactly what it saw when a price was set. Every published version is also an Iceberg snapshot, so time travel is possible. A partner fix for a batch we withheld (e.g. Punjab's area units) arrives the same way, as a correction, and is never patched by hand in our tables.
- **Late data** is the same mechanism: a late delivery for an older month triggers that partition and everything downstream of it.
- **Backfills** select a partition range in Dagster, e.g. when a rule or alias table changes. Rule changes are code, so they go through PR review, and the backfill is run deliberately.

## Where checks sit, and what happens on failure

| Stage | Checks | On block | On warn |
|---|---|---|---|
| Landing | file present, expected columns, encoding, row count vs last delivery (±50%) | delivery quarantined, partner contact alerted | logged |
| Clean | non-empty file, key fields present, unique natural key, known seasons and crops (C01, C02, C04, C05, C06) | run stops, nothing published | n/a (all blocking) |
| Model | missing production, negative values, units, Whole Year overlap, zero batches, ceilings, district history (C03, C07–C12); our own invariants (P01–P03, blocking) | **staging snapshot discarded; consumers keep the last good version** | `mart.fact_dq.dq_flags`; ineligible rows filtered out of `mart.yield_series` |
| Geo | district match rate below 90% (G01), crop area > 2x land area (G02) | match-rate drop blocks (wrong boundary file) | listed in `unmatched_districts.csv` |
| Batch (new) | more than half of one state-crop-year breaks the crop ceiling (e.g. Punjab sugarcane 2011, area in '000 ha) | that batch is withheld and sent back to the partner; the rest publishes | n/a |

Quality flags live in a separate table (`mart.fact_dq`) keyed 1:1 to the fact table, so the fact table always holds exactly what the partner sent. A rule change re-runs only the flags, not the ingest.

The model is always built in staging and only swapped into place after the blocking checks pass. Locally this is one DuckDB transaction around raw → quality (`src/pipeline.py`; tested in `test_blocked_run_keeps_previous_version`); in production it is an Iceberg branch/snapshot swap. A bad delivery therefore never reaches pricing in a half-loaded state. Warn thresholds live in code next to the rule and are reviewed like any other code change.

## Storage layers and AWS layout

```
s3://pula-landing/   as delivered, immutable, lifecycle → Glacier after 1 year
s3://pula-lake/raw/      Iceberg, text columns + source hash/line   partitioned by country, delivery_month
s3://pula-lake/clean/    Iceberg, typed                             partitioned by country
s3://pula-lake/mart/     Iceberg: dim_*, fact_crop_production, fact_history, yield_series
s3://pula-lake/dq/       check results + failing-row samples per run (audit trail)
s3://pula-lake/geo/      boundary vintages as GeoParquet, versioned by source + date, plus an
                         LGD district-lineage table (splits/renames) so each crop year joins to the
                         boundary as it was that year
```
Glue Catalog holds the table metadata. Athena serves analysts, and DuckDB reading Iceberg serves notebooks. Compute runs on ECS Fargate tasks launched by Dagster.

**Rough cost drivers** (the data is small, so fixed costs dominate):
1. **The always-on orchestrator** (Dagster webserver/daemon on Fargate plus a small RDS instance): roughly $60–120 a month. This is the biggest line item.
2. **Run compute.** Monthly runs of minutes each on Fargate cost a few dollars a month. Backfills are where this grows.
3. **Query scanning.** Athena charges about $5 per TB scanned. Partitioning by country keeps this negligible unless someone runs `SELECT *` in a loop.
4. **Storage.** Gigabytes on S3 cost under $5 a month. Keep raw history forever; it is cheap and it is the audit trail.

## Monitoring, alerting, and telling consumers what changed

- **Pipeline health:** Dagster run failures and asset-check failures go to a Slack channel, plus the on-call data engineer. A freshness policy per partition raises an alert when an expected partner delivery is late.
- **Data health:** each run records check pass/fail counts in `dq.check_results`. A small dashboard tracks trends such as match rate, % of rows excluded and rows per delivery, and a jump against the last 6 runs raises an alert even when every check passes.
- **Consumers learn about changes through three channels:**
  1. **`mart.changelog`**, written on every publish: the partition, the delivery hash, rows added, changed and removed, and the districts whose 5-year mean yield moved more than 5%.
  2. **An automated Slack/email digest** to the pricing channel, built from that changelog. It states what changed, why (new delivery, correction or rule change) and links to the DQ report.
  3. **Versioned outputs.** Pricing pins an Iceberg snapshot ID when it sets a price, so their numbers never change underneath them. They move to a new version deliberately.
- Schema changes to `mart` tables follow a **data contract**: additive changes ship freely, while breaking changes get a new versioned view and a deprecation window.
