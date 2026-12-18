"""The whole pipeline, in order.

  1. data       fetch boundaries; check the crop CSV is present
  2. raw        load the CSV unchanged (text)                       ingestion.py
  3. clean      type and tidy                                       cleaning.py
                -> clean-stage checks (blocking)                    data_quality.py
  4. model      dimensions, fact (PK enforced), yield               transformations.py
  5. quality    dq_flags + is_pricing_eligible, pricing view
                -> model-stage checks
     Steps 2-5 run in ONE transaction: if any blocking check fails, everything is
     rolled back and the previous published version stays in place.
  6. geo        matching, land area, plausibility, rice layer + map   geospatial.py
                -> geo checks
  7. report     reports/dq_report.md
"""
from pathlib import Path

from . import cleaning, data_quality as dq, database as db, geospatial, ingestion, transformations


def log(msg: str) -> None:
    print(f"[pipeline] {msg}", flush=True)


def run(csv_path: Path = db.CROP_CSV, db_path: Path = db.DB_PATH, reports_dir: Path = db.REPORTS_DIR,
        outputs_dir: Path = db.OUTPUTS_DIR, with_geo: bool = True, fetch: bool = True,
        checks: list | None = None) -> int:
    """Returns 0 on success, 1 if a blocking check failed."""
    for d in (reports_dir, outputs_dir):
        d.mkdir(parents=True, exist_ok=True)
    if fetch:
        ingestion.ensure_data(with_geo)
    checks = dq.CHECKS if checks is None else checks
    con = db.connect(db_path)
    results: list[dq.Result] = []
    run_info: dict = {}

    def finish(code: int, extra: list[str] | None = None, top: str = "") -> int:
        dq.save_results(con, results)
        if code:
            top = ("## Run blocked\n\nA blocking check failed (see BLOCK above). Everything was rolled "
                   "back; the previously published tables are unchanged.\n")
        dq.write_report(reports_dir / "dq_report.md", results, run_info, extra or [], top)
        con.close()
        log(f"report: {reports_dir / 'dq_report.md'}")
        return code

    blocked_at = None
    con.execute("BEGIN TRANSACTION")
    try:
        transformations.create_schema(con)
        ingestion.load_reference(con)
        run_info.update(ingestion.load_raw(con, csv_path))
        log(f"raw: {run_info['rows']:,} rows from {run_info['file']}")

        n = cleaning.build_clean(con)
        log(f"clean: {n:,} rows")
        results += dq.run_checks(con, "clean", checks)
        if dq.blocking(results):
            blocked_at = "clean"
        else:
            transformations.build_model(con)
            transformations.build_quality(con)
            results += dq.run_checks(con, "model", checks)
            if dq.blocking(results):
                blocked_at = "model"
            else:
                run_info["outcome"] = transformations.summary(con)
    except ingestion.SchemaError as e:
        con.execute("ROLLBACK")
        log(f"BLOCKED: {e}")
        con.close()
        return 1
    except Exception:
        con.execute("ROLLBACK")      # never leave a half-built model behind
        con.close()
        raise

    if blocked_at:
        con.execute("ROLLBACK")      # publish nothing; the previous tables stay as they were
        log(f"BLOCKED at {blocked_at} stage: " + ", ".join(r.check.id for r in dq.blocking(results)))
        return finish(1)
    con.execute("COMMIT")
    log("model: " + ", ".join(f"{k} {v:,}" for k, v in run_info["outcome"].items()))

    extra = ["## Quality flags on the fact table\n", dq.md(dq.flag_counts(con)),
             "### Rows over the crop ceiling, grouped by batch (C11)\n\n"
             "Errors come in whole state-crop-year batches, which points to the partner's export, not to single typos.\n",
             dq.md(dq.ceiling_batches(con))]

    code = 0
    if with_geo:
        g = geospatial.run(con, reports_dir, outputs_dir)
        geo_results = dq.run_checks(con, "geo", checks)
        results += geo_results
        extra.append(geospatial.report_section(g, dq.md))
        log(f"geo: {g['auto'].shapeID.notna().mean():.1%} automatic match, "
            f"{g['final'].shapeID.notna().mean():.1%} with aliases")
        code = 1 if dq.blocking(geo_results) else 0

    return finish(code, extra, dq.top_issues(con))
