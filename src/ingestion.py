"""Getting the data, and the raw layer.

Raw = the partner file exactly as delivered. Every column is stored as text, so
nothing is coerced or lost on the way in: an empty Production cell stays "".
Typing happens in the clean layer, where failures can be counted.
"""
import hashlib
import json
import shutil
import subprocess
import urllib.request
from pathlib import Path

import duckdb
import pandas as pd

from . import database as db

EXPECTED_COLUMNS = ["State_Name", "District_Name", "Crop_Year", "Season", "Crop", "Area", "Production"]
KAGGLE_DATASET = "abhinand05/crop-production-in-india"
GEOBOUNDARIES_API = "https://www.geoboundaries.org/api/current/gbOpen/IND/{level}/"


class SchemaError(RuntimeError):
    """The delivery does not have the expected columns. Blocks the run."""


# ------------------------------------------------------------------ fetching

def fetch_boundaries() -> None:
    """Simplified ADM1/ADM2 GeoJSON from the geoBoundaries API (no credentials needed)."""
    db.BOUNDARY_DIR.mkdir(parents=True, exist_ok=True)
    for level, target in (("ADM1", db.ADM1_FILE), ("ADM2", db.ADM2_FILE)):
        if target.exists():
            continue
        meta = json.load(urllib.request.urlopen(GEOBOUNDARIES_API.format(level=level), timeout=60))
        print(f"downloading {target.name} (geoBoundaries build {meta.get('buildDate', '?')})")
        with urllib.request.urlopen(meta["simplifiedGeometryGeoJSON"], timeout=300) as r, open(target, "wb") as f:
            shutil.copyfileobj(r, f)


def fetch_crops() -> None:
    """Kaggle needs an API token. Use the kaggle CLI if it is set up, otherwise explain the manual step."""
    if db.CROP_CSV.exists():
        return
    db.RAW_DIR.mkdir(parents=True, exist_ok=True)
    if shutil.which("kaggle") and (Path.home() / ".kaggle" / "kaggle.json").exists():
        subprocess.run(["kaggle", "datasets", "download", "-d", KAGGLE_DATASET,
                        "-p", str(db.RAW_DIR), "--unzip"], check=True)
    if not db.CROP_CSV.exists():
        raise FileNotFoundError(
            f"\n{db.CROP_CSV} is missing. Download it once by hand:\n"
            f"  1. https://www.kaggle.com/datasets/{KAGGLE_DATASET} -> Download\n"
            f"  2. unzip and put crop_production.csv in {db.RAW_DIR}\n"
            f"(or set up the kaggle CLI with ~/.kaggle/kaggle.json and rerun)")


def ensure_data(with_geo: bool = True) -> None:
    fetch_crops()
    if with_geo:
        fetch_boundaries()


# ------------------------------------------------------------------ loading

def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_raw(csv_path: Path) -> pd.DataFrame:
    """Read every column as text; keep_default_na=False stops pandas turning '' into NaN."""
    df = pd.read_csv(csv_path, dtype=str, keep_default_na=False, encoding="utf-8")
    if list(df.columns) != EXPECTED_COLUMNS:
        raise SchemaError(f"columns {list(df.columns)} != expected {EXPECTED_COLUMNS}")
    df["_source_line"] = range(2, len(df) + 2)      # line in the file (header is line 1)
    return df


def load_raw(con: duckdb.DuckDBPyConnection, csv_path: Path) -> dict:
    """Replace raw.crop_production with the file. CREATE OR REPLACE, never append,
    so loading the same file twice gives the same table."""
    df = read_raw(csv_path)
    con.register("raw_df", df)
    con.execute("CREATE OR REPLACE TABLE raw.crop_production AS SELECT * FROM raw_df ORDER BY _source_line")
    con.unregister("raw_df")
    sha = file_sha256(csv_path)
    con.execute("""CREATE TABLE IF NOT EXISTS meta.load_log (
                       source_sha256 VARCHAR PRIMARY KEY, source_file VARCHAR, row_count BIGINT,
                       first_loaded_at TIMESTAMP, last_loaded_at TIMESTAMP)""")
    con.execute("""INSERT INTO meta.load_log VALUES (?, ?, ?, now(), now())
                   ON CONFLICT (source_sha256) DO UPDATE SET last_loaded_at = now()""",
                [sha, csv_path.name, len(df)])
    return {"file": csv_path.name, "sha256": sha, "rows": len(df)}


def load_reference(con: duckdb.DuckDBPyConnection) -> None:
    """Crop units, tonne conversions, aggregate flags and yield ceilings (data/reference/crop_reference.csv)."""
    path = db.REFERENCE_DIR / "crop_reference.csv"
    con.execute(f"""
        CREATE OR REPLACE TABLE ref.crop AS
        SELECT crop_name, crop_group, production_unit,
               TRY_CAST(nullif(to_tonnes_factor, '') AS DOUBLE)         AS to_tonnes_factor,
               CAST(is_aggregate AS BOOLEAN)                            AS is_aggregate,
               TRY_CAST(nullif(max_plausible_yield_t_ha, '') AS DOUBLE) AS max_plausible_yield_t_ha
        FROM read_csv('{path}', header = true, all_varchar = true)""")
