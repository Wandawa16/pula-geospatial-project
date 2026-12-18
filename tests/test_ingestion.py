import pytest

from src import ingestion
from tests.conftest import FIXTURES


def test_raw_is_unchanged_text():
    df = ingestion.read_raw(FIXTURES / "crop_small.csv")
    from pandas.api.types import is_string_dtype
    assert all(is_string_dtype(df[c]) for c in ingestion.EXPECTED_COLUMNS)
    row = df[(df.Crop == "Rice") & (df.Season.str.startswith("Rabi"))].iloc[0]
    assert row.Production == ""                       # empty stays empty, not NaN or 0
    assert df.Season.iloc[0] == "Kharif     "         # whitespace preserved in raw
    assert df._source_line.iloc[0] == 2               # header is line 1


def test_schema_change_is_rejected(tmp_path):
    bad = tmp_path / "renamed.csv"
    bad.write_text("State,District_Name,Crop_Year,Season,Crop,Area,Production\nA,B,2010,Kharif,Rice,1,1\n")
    with pytest.raises(ingestion.SchemaError):
        ingestion.read_raw(bad)


def test_schema_change_blocks_pipeline(tmp_path):
    from tests.conftest import run_on
    bad = tmp_path / "renamed.csv"
    bad.write_text("State,District_Name,Crop_Year,Season,Crop,Area,Production\nA,B,2010,Kharif,Rice,1,1\n")
    code, _ = run_on(bad, tmp_path)
    assert code == 1


def test_load_log_upserts_on_file_hash(built):
    n = built.execute("SELECT count(*) FROM meta.load_log").fetchone()[0]
    assert n == 1
