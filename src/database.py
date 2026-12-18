"""Paths, the DuckDB connection, and running the SQL files."""
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
BOUNDARY_DIR = ROOT / "data" / "boundaries"
REFERENCE_DIR = ROOT / "data" / "reference"
SQL_DIR = ROOT / "sql"
REPORTS_DIR = ROOT / "reports"
OUTPUTS_DIR = ROOT / "outputs"
DB_PATH = ROOT / "warehouse" / "pula.duckdb"

CROP_CSV = RAW_DIR / "crop_production.csv"
ADM1_FILE = BOUNDARY_DIR / "geoBoundaries-IND-ADM1_simplified.geojson"
ADM2_FILE = BOUNDARY_DIR / "geoBoundaries-IND-ADM2_simplified.geojson"


def connect(db_path: Path = DB_PATH) -> duckdb.DuckDBPyConnection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(db_path))


def run_sql_file(con: duckdb.DuckDBPyConnection, name: str) -> None:
    con.execute((SQL_DIR / name).read_text())


def sql_steps(name: str) -> dict[str, str]:
    """Split a SQL file into its '-- @step <name>' blocks."""
    steps, current = {}, None
    for line in (SQL_DIR / name).read_text().splitlines():
        if line.startswith("-- @step"):
            current = line.split()[2]
            steps[current] = ""
        elif current:
            steps[current] += line + "\n"
    return steps


def run_sql_step(con: duckdb.DuckDBPyConnection, name: str, step: str) -> None:
    con.execute(sql_steps(name)[step])
