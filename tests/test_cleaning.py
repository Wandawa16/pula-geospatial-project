import duckdb

from src import cleaning, database as db


def macros():
    con = duckdb.connect()
    db.run_sql_file(con, "schema.sql")
    return con


def test_sql_name_macro():
    con = macros()
    assert con.execute("SELECT clean.norm_name('  Kharif     ')").fetchone()[0] == "KHARIF"
    assert con.execute("SELECT clean.norm_name('North   goa ')").fetchone()[0] == "NORTH GOA"


def test_sql_number_macro_keeps_missing_as_null():
    con = macros()
    assert con.execute("SELECT clean.to_number('')").fetchone()[0] is None
    assert con.execute("SELECT clean.to_number('NaN')").fetchone()[0] is None
    assert con.execute("SELECT clean.to_number('1,234.5')").fetchone()[0] == 1234.5
    assert con.execute("SELECT clean.to_number('0')").fetchone()[0] == 0


def test_python_name_keys():
    assert cleaning.norm_name("Bihār") == "BIHAR"
    assert cleaning.norm_name("Andaman & Nicobar Islands") == "ANDAMAN AND NICOBAR ISLANDS"
    assert cleaning.norm_name("  North-Goa District ") == "NORTH GOA"
    assert cleaning.squash("KANCHIPURAM") == cleaning.squash("Kancheepuram")
    assert cleaning.squash("HOOGHLY") == cleaning.squash("Hugli")
    assert cleaning.squash("KOREA") != cleaning.squash("Korba")


def test_clean_keeps_every_row_and_merges_whitespace_variants(built):
    raw = built.execute("SELECT count(*) FROM raw.crop_production").fetchone()[0]
    clean = built.execute("SELECT count(*) FROM clean.crop_production").fetchone()[0]
    assert raw == clean
    # ' ANANTAPUR ' and 'ANANTAPUR' are one district
    assert built.execute("SELECT count(*) FROM mart.dim_district WHERE district_name LIKE '%ANANTAPUR%'").fetchone()[0] == 1
    assert built.execute("SELECT count(DISTINCT season) FROM clean.crop_production").fetchone()[0] == 6
