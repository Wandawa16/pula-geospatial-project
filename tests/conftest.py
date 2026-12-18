from pathlib import Path

import duckdb
import pytest

from src import pipeline

FIXTURES = Path(__file__).parent / "fixtures"


def run_on(csv: Path, tmp: Path, **kw) -> tuple[int, Path]:
    db_path = tmp / "test.duckdb"
    code = pipeline.run(csv_path=csv, db_path=db_path, reports_dir=tmp / "reports",
                        outputs_dir=tmp / "outputs", with_geo=False, fetch=False, **kw)
    return code, db_path


@pytest.fixture(scope="session")
def built(tmp_path_factory):
    """Pipeline run (Parts A+B) on the small fixture; yields a read-only connection."""
    tmp = tmp_path_factory.mktemp("built")
    code, db_path = run_on(FIXTURES / "crop_small.csv", tmp)
    assert code == 0
    con = duckdb.connect(str(db_path), read_only=True)
    yield con
    con.close()


def fact_row(con, district, crop, year, season):
    return con.execute("""
        SELECT r.*, q.dq_flags, q.is_pricing_eligible
        FROM mart.fact_readable r JOIN mart.fact_dq q USING (district_id, crop_year, season_code, crop_id)
        WHERE r.district_name = ? AND r.crop_name = ? AND r.crop_year = ? AND r.season_code = ?""",
        [district, crop, year, season]).fetchdf().iloc[0]
