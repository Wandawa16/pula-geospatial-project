"""Part B: automated data-quality checks and the dq_report.md.

Every check is a SQL query that returns the rows that FAIL. The runner counts
them, keeps 5 examples and decides pass / warn / block.

  severity  block = stop the run, publish nothing (rolled back)
            warn  = continue; the rows are handled by the check's action
  action    fix     = corrected in code
            flag    = kept, tagged in mart.fact_dq.dq_flags
            exclude = kept for audit, but not in mart.yield_series (pricing)

Stages: "clean" checks run before the model is built, "model" checks after it
(inside the same transaction), "geo" checks after Part C.
"""
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd

MIN_YEAR, MAX_YEAR = 1997, 2015


@dataclass
class Check:
    id: str
    name: str
    category: str      # completeness | uniqueness | valid_values | consistency | plausibility
    rule: str
    severity: str      # block | warn
    action: str        # fix | flag | exclude | none
    why: str
    sql: str           # returns the FAILING rows
    stage: str = "model"
    denominator_sql: str = "SELECT count(*) FROM raw.crop_production"


@dataclass
class Result:
    check: Check
    failing: int
    total: int
    status: str        # pass | warn | BLOCK
    examples: pd.DataFrame = field(repr=False, default=None)


def _flag(name: str) -> str:
    """Rows of the readable fact that carry a given dq flag."""
    return f"""SELECT r.state_name, r.district_name, r.crop_name, r.season_code, r.crop_year,
                      r.area_ha, r.production_value, r.production_unit, r.yield_t_ha, r.source_line
               FROM mart.fact_readable r
               JOIN mart.fact_dq q USING (district_id, crop_year, season_code, crop_id)
               WHERE list_contains(q.dq_flags, '{name}')"""


CHECKS = [
    # ------------------------------------------------------------ completeness
    Check("C01", "raw_not_empty", "completeness",
          "The delivery has at least one data row.", "block", "none",
          "An empty file is a failed delivery, not a dataset.",
          "SELECT 'empty file' AS problem WHERE (SELECT count(*) FROM raw.crop_production) = 0",
          stage="clean"),
    Check("C02", "key_fields_present", "completeness",
          f"State, district, season and crop are present and Crop_Year is a year in {MIN_YEAR}-{MAX_YEAR}.",
          "block", "none",
          "A row without its key can't be placed in any series. Any such row means a broken "
          "export, so the whole delivery goes back to the partner.",
          f"""SELECT _source_line, state_name, district_name, crop_year, season, crop_name
              FROM clean.crop_production
              WHERE state_name = '' OR district_name = '' OR season = '' OR coalesce(crop_name, '') = ''
                 OR crop_year IS NULL OR crop_year NOT BETWEEN {MIN_YEAR} AND {MAX_YEAR}""",
          stage="clean"),
    Check("C03", "production_present", "completeness",
          "Production is reported.", "warn", "flag",
          "Missing is not zero: treating it as 0 would invent crop failures. Kept, with no yield, "
          "so it drops out of the series instead of pulling it down.",
          _flag("production_missing")),

    # ------------------------------------------------------------ uniqueness
    Check("C04", "unique_natural_key", "uniqueness",
          "One row per state, district, year, season and crop.", "block", "none",
          "Duplicates either double count or contradict each other, and there is no basis for "
          "choosing between them. The fact table's primary key would also reject them.",
          """SELECT state_name, district_name, crop_year, season, crop_name, count(*) AS n
             FROM clean.crop_production GROUP BY ALL HAVING count(*) > 1""",
          stage="clean"),

    # ------------------------------------------------------------ valid values
    Check("C05", "season_known", "valid_values",
          "Season is one of the six in ref.season.", "block", "none",
          "A new season label changes what a series means (it could overlap existing ones); "
          "a person must map it in sql/schema.sql first.",
          """SELECT season, count(*) AS n FROM clean.crop_production
             WHERE season NOT IN (SELECT season FROM ref.season) GROUP BY 1""",
          stage="clean"),
    Check("C06", "crop_in_reference", "valid_values",
          "Every crop has a row in data/reference/crop_reference.csv.", "block", "none",
          "Without its unit, tonne conversion and ceiling a crop can't get a yield. A new crop "
          "is added to the reference file deliberately, not guessed.",
          """SELECT crop_name, count(*) AS n FROM clean.crop_production
             WHERE crop_name NOT IN (SELECT crop_name FROM ref.crop) GROUP BY 1""",
          stage="clean"),
    Check("C07", "non_negative", "valid_values",
          "Area and production are not negative.", "warn", "exclude",
          "Physically impossible.", _flag("negative_value")),
    Check("C08", "unit_is_tonnes", "valid_values",
          "Production is in tonnes.", "warn", "fix",
          "Cotton(lint) is published in bales of 170 kg and Jute/Mesta in bales of 180 kg (their "
          "median 'yields' of 1.4 and 9.3 per ha only make sense as bales); converted to tonnes. "
          "Coconut is in nuts in some states and other units in others (state medians ~3 to "
          "~11,000 per ha), so it gets no yield.",
          """SELECT state_name, district_name, crop_name, production_unit, crop_year, production_value
             FROM mart.fact_readable WHERE production_unit <> 'tonnes'"""),

    # ------------------------------------------------------------ consistency between rows
    Check("C09", "whole_year_vs_seasonal", "consistency",
          "A district/crop/year doesn't report both a 'Whole Year' row and seasonal rows.",
          "warn", "flag",
          "Each season is its own yield series, so yields are fine. But summing area across "
          "seasons would double count, so the Whole Year row is left out of area totals (Part C).",
          _flag("whole_year_overlap")),
    Check("C10", "zero_production_batches", "consistency",
          "Zero production on planted area isn't concentrated in a state-year (>10% of its rows).",
          "warn", "exclude",
          "In MP and Tamil Nadu 2002-03 (~30% of all rows), Rajasthan 2002-03 (~16%) and Haryana 1999-2003 (~35%) rows are 0: non-reporting "
          "keyed as 0, not mass crop failure. Scattered zeros elsewhere (426 rows) may be real "
          "total losses and are kept, flagged 'zero_production'.",
          _flag("zero_production_batch")),

    # ------------------------------------------------------------ plausibility
    Check("C11", "yield_below_crop_max", "plausibility",
          "Yield is below the crop's ceiling in crop_reference.csv.", "warn", "exclude",
          "Far above any real district yield = a unit or keying error (Punjab sugarcane 2011 has "
          "area in '000 ha: 88,000 t/ha). Left in, it raises the mean and makes losses look rarer. "
          "Excluded, not auto-corrected: the fix is a partner query.",
          _flag("yield_above_crop_max") + " ORDER BY r.yield_t_ha DESC"),
    Check("C12", "yield_vs_district_history", "plausibility",
          "Yield is within 5x of the median of its own district/crop/season series (5+ years).",
          "warn", "exclude high / flag low",
          "5x above its own history isn't credible, so excluded. 5x below may be a real drought - "
          "exactly what an index product pays for - so kept and flagged; dropping it would underprice.",
          _flag("yield_high_vs_history") + " UNION ALL " + _flag("yield_low_vs_history")),

    # ------------------------------------------------------------ invariants on our own output
    Check("P01", "every_raw_row_in_fact", "completeness",
          "Every raw row is in the fact table.", "block", "none",
          "Rows must never vanish silently between layers.",
          """SELECT raw_n, fact_n FROM (SELECT (SELECT count(*) FROM raw.crop_production) AS raw_n,
                                               (SELECT count(*) FROM mart.fact_crop_production) AS fact_n)
             WHERE raw_n <> fact_n"""),
    Check("P02", "fact_dq_one_to_one", "uniqueness",
          "Every fact row has exactly one quality row.", "block", "none",
          "Otherwise a row could reach pricing without being judged.",
          """SELECT f.district_id, f.crop_year, f.season_code, f.crop_id
             FROM mart.fact_crop_production f
             LEFT JOIN mart.fact_dq q USING (district_id, crop_year, season_code, crop_id)
             WHERE q.district_id IS NULL"""),
    Check("P03", "eligible_yield_valid", "valid_values",
          "Every pricing-eligible yield is finite and >= 0.", "block", "none",
          "A NaN or negative yield in the pricing series is a pipeline bug.",
          "SELECT * FROM mart.yield_series WHERE yield_t_ha IS NULL OR yield_t_ha < 0 OR isinf(yield_t_ha) OR isnan(yield_t_ha)"),

    # ------------------------------------------------------------ geospatial (Part C)
    Check("G01", "district_match_rate", "consistency",
          "At least 90% of crop districts match a boundary polygon.", "block", "none",
          "A lower rate means the wrong boundary file or a broken state mapping.",
          """SELECT 'match rate ' || round(100 * avg(CASE WHEN shapeID IS NOT NULL THEN 1 ELSE 0 END), 1) || '%' AS problem
             FROM geo.district_match HAVING avg(CASE WHEN shapeID IS NOT NULL THEN 1 ELSE 0 END) < 0.90""",
          stage="geo", denominator_sql="SELECT 1"),
    Check("G02", "crop_area_within_land_area", "plausibility",
          "Gross reported crop area of a district-year is at most 2x its land area.", "warn", "flag",
          "Double cropping makes >1 possible (India averages ~1.4 harvests per field, Punjab ~1.9); "
          ">2 is not. Mostly districts that were split after the data was collected: see "
          "unmatched_districts.csv, reason territory_changed_after_data.",
          """SELECT shapeName, state, crop_year, round(gross_crop_area_ha) AS gross_crop_area_ha,
                    round(land_area_ha) AS land_area_ha, round(ratio, 2) AS ratio
             FROM geo.area_plausibility WHERE ratio > 2 ORDER BY ratio DESC""",
          stage="geo", denominator_sql="SELECT count(*) FROM geo.area_plausibility"),
]


def run_checks(con: duckdb.DuckDBPyConnection, stage: str, checks: list[Check] | None = None) -> list[Result]:
    out = []
    for c in (checks if checks is not None else CHECKS):
        if c.stage != stage:
            continue
        failing = con.execute(f"SELECT count(*) FROM ({c.sql})").fetchone()[0]
        total = con.execute(c.denominator_sql).fetchone()[0]
        examples = con.execute(f"SELECT * FROM ({c.sql}) LIMIT 5").df()
        status = "pass" if failing == 0 else ("BLOCK" if c.severity == "block" else "warn")
        out.append(Result(c, failing, total, status, examples))
    return out


def blocking(results: list[Result]) -> list[Result]:
    return [r for r in results if r.status == "BLOCK"]


def save_results(con: duckdb.DuckDBPyConnection, results: list[Result]) -> None:
    """Replaced each run, so reruns stay identical."""
    df = pd.DataFrame([dict(check_id=r.check.id, name=r.check.name, category=r.check.category,
                            severity=r.check.severity, action=r.check.action, stage=r.check.stage,
                            failing_rows=r.failing, status=r.status) for r in results])
    con.execute("CREATE SCHEMA IF NOT EXISTS dq")     # may have been rolled back on a blocked first run
    con.register("dq_df", df)
    con.execute("CREATE OR REPLACE TABLE dq.check_results AS SELECT * FROM dq_df")
    con.unregister("dq_df")


# ------------------------------------------------------------------ report

def md(df: pd.DataFrame, width: int = 40) -> str:
    """Markdown table without extra dependencies. Handles NaN and lists."""
    def cell(v):
        if v is None or (isinstance(v, float) and v != v):
            return ""
        if isinstance(v, float):
            return f"{v:,.2f}"
        if hasattr(v, "tolist"):
            v = ", ".join(map(str, v.tolist()))
        return str(v).replace("|", "/")[:width]
    if df is None or df.empty:
        return "_none_\n"
    lines = ["| " + " | ".join(map(str, df.columns)) + " |", "|" + "---|" * len(df.columns)]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(lines) + "\n"


def write_report(path: Path, results: list[Result], run_info: dict, extra_sections: list[str],
                 top_issues: str) -> None:
    summary = pd.DataFrame([{
        "id": r.check.id, "check": r.check.name, "category": r.check.category,
        "severity": r.check.severity, "result": r.status, "failing rows": f"{r.failing:,}",
        "% of rows": f"{100 * r.failing / r.total:.2f}%" if r.total and r.check.denominator_sql != "SELECT 1" else "",
        "action": r.check.action} for r in results])
    parts = [
        "# Data quality report\n",
        f"Generated {date.today().isoformat()} by `run_pipeline.py`. Source `{run_info.get('file')}` "
        f"(sha256 `{run_info.get('sha256', '')[:12]}…`), {run_info.get('rows', 0):,} rows.\n",
        "**Severity:** *block* stops the run and publishes nothing; *warn* continues and handles the rows "
        "by the action. **Action:** *fix* = corrected in code, *flag* = kept and tagged in "
        "`mart.fact_dq.dq_flags`, *exclude* = kept for audit but not in `mart.yield_series` (pricing).\n",
        "## Outcome\n",
        "\n".join(f"- {k}: **{v:,}**" if isinstance(v, int) else f"- {k}: **{v}**"
                  for k, v in run_info.get("outcome", {}).items()) + "\n",
        "## Checks\n", md(summary),
    ]
    parts += extra_sections
    parts.append("## Check details\n")
    for r in results:
        c = r.check
        parts.append(f"### {c.id} {c.name}: {r.status}, {r.failing:,} failing\n\n"
                     f"- **Rule:** {c.rule}\n- **Severity:** {c.severity}\n"
                     f"- **Action:** {c.action}. {c.why}\n")
        if r.failing:
            parts.append("Examples:\n\n" + md(r.examples))
    parts.append(top_issues)
    path.write_text("\n".join(parts), encoding="utf-8")


def flag_counts(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    return con.execute("""SELECT unnest(dq_flags) AS flag, count(*) AS rows
                          FROM mart.fact_dq GROUP BY 1 ORDER BY 2 DESC""").df()


def ceiling_batches(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """C11 breaches grouped by state-crop-year: errors come in batches, not single rows."""
    return con.execute("""
        SELECT r.state_name, r.crop_name, r.crop_year, count(*) AS rows_over_ceiling,
               round(median(r.area_ha)) AS median_area_ha, round(median(r.yield_t_ha), 1) AS median_yield_t_ha
        FROM mart.fact_readable r JOIN mart.fact_dq q USING (district_id, crop_year, season_code, crop_id)
        WHERE list_contains(q.dq_flags, 'yield_above_crop_max')
        GROUP BY ALL ORDER BY rows_over_ceiling DESC LIMIT 10""").df()


def top_issues(con: duckdb.DuckDBPyConnection) -> str:
    """The closing section the brief asks for. Judgement is written here; numbers come from the run."""
    n = dict(con.execute("SELECT unnest(dq_flags), count(*) FROM mart.fact_dq GROUP BY 1").fetchall())
    g = lambda k: f"{n.get(k, 0):,}"
    only_hist = con.execute("""SELECT count(*) FROM mart.fact_dq WHERE list_contains(dq_flags, 'yield_high_vs_history')
                               AND NOT list_contains(dq_flags, 'yield_above_crop_max')""").fetchone()[0]
    return f"""## The three issues that would most distort a yield series for insurance pricing

An area-yield index pays when a district's yield falls below a trigger set from its history.
So the most damaging errors are the ones that move the *low end* of the series or the *mean* it is
measured against.

**1. Zeros that are really missing data ({g('zero_production_batch')} rows).**
In Madhya Pradesh and Tamil Nadu (2002-03, ~30% of all rows), Rajasthan (2002-03, ~16%) and Haryana (1999-2003, ~35%) rows report 0
production on planted area. That is non-reporting keyed as 0, not mass crop failure. Left in, each
looks like a total loss, so the product would appear to pay out far more often than it would in
reality and be mispriced. This ranks first because it hits exactly the tail that triggers payouts.
*Excluded* (rule C10); the {g('zero_production')} scattered zeros elsewhere are kept and flagged
because they may be real losses.

**2. Unit and scale errors in whole state-crop-year batches ({g('yield_above_crop_max')} rows above the crop
ceiling, plus {only_hist:,} more caught only by the district-history check).**
Punjab sugarcane 2011 reports area in thousand hectares (88,000 t/ha); Tamil Nadu sugarcane 1997 and
Maharashtra cotton 1997 are scaled wrong for every district. A few huge values raise the mean and the
variance, so a trigger set from that mean is wrong for every district in the batch. *Excluded*
(C11, C12), not auto-corrected: the right fix is a partner query, then a recorded correction.

**3. Units that differ between crops and states but look comparable.**
Cotton and jute are published in bales, coconut in nuts in some states and other units in others,
Rice and Paddy are separate crops (paddy is unmilled, ~1.5x heavier). Every number then reads as
"tonnes per hectare", so the error is silent: comparing districts or mixing rice with paddy gives
wrong yields with no visible sign. *Fixed* by converting bales to tonnes ({g('converted_from_bales')} rows),
keeping Rice and Paddy apart, and giving coconut no yield ({g('unit_inconsistent')} rows).

Missing production ({g('production_missing')} rows) is the largest single count but less dangerous: it is
NULL, so it drops out of the series instead of pulling it in one direction.
"""
