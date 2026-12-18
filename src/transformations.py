"""Model layer (dimensions, fact, yield) and the Part B quality decisions."""
import duckdb

from . import database as db


def create_schema(con: duckdb.DuckDBPyConnection) -> None:
    """Schemas, macros, lookups, and empty mart tables with their keys (sql/schema.sql).
    Mart tables are dropped and recreated every run: with hashed IDs, the same input
    always gives the same tables (idempotent)."""
    db.run_sql_file(con, "schema.sql")


def build_model(con: duckdb.DuckDBPyConnection) -> None:
    """Fill dimensions and fact, compute yield (transformations.sql @model)."""
    db.run_sql_step(con, "transformations.sql", "model")


def build_quality(con: duckdb.DuckDBPyConnection) -> None:
    """dq_flags + is_pricing_eligible per fact row, and the mart.yield_series view."""
    db.run_sql_step(con, "transformations.sql", "quality")


def summary(con: duckdb.DuckDBPyConnection) -> dict:
    r = con.execute("""
        SELECT (SELECT count(*) FROM raw.crop_production),
               (SELECT count(*) FROM mart.fact_crop_production),
               (SELECT count(*) FROM mart.fact_dq WHERE is_pricing_eligible),
               (SELECT count(*) FROM mart.dim_state),
               (SELECT count(*) FROM mart.dim_district),
               (SELECT count(*) FROM mart.dim_crop)""").fetchone()
    return dict(zip(["raw rows", "fact rows", "pricing-eligible rows", "states", "districts", "crops"], r))
