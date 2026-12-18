import duckdb
import pytest

from src import data_quality as dq
from tests.conftest import FIXTURES, fact_row, run_on


# ---------------------------------------------------------------- model + yield (Part A)

def test_yield_and_bale_conversion(built):
    assert fact_row(built, "ANANTAPUR", "Rice", 2010, "KHARIF").yield_t_ha == pytest.approx(2.5)
    cotton = fact_row(built, "ANANTAPUR", "Cotton(lint)", 2010, "KHARIF")
    assert cotton.production_t == pytest.approx(300 * 0.17)          # bales of 170 kg
    assert "converted_from_bales" in list(cotton.dq_flags)


def test_primary_key_is_enforced(built, tmp_path):
    code, db_path = run_on(FIXTURES / "crop_small.csv", tmp_path)
    con = duckdb.connect(str(db_path))
    with pytest.raises(duckdb.ConstraintException):
        con.execute("INSERT INTO mart.fact_crop_production SELECT * FROM mart.fact_crop_production LIMIT 1")


def test_idempotent(tmp_path):
    def fingerprint(db_path):
        con = duckdb.connect(str(db_path), read_only=True)
        out = {t: con.execute(f"SELECT count(*), md5(string_agg(CAST(x AS VARCHAR), '|' "
                              f"ORDER BY CAST(x AS VARCHAR))) FROM {t} x").fetchone()
               for t in ["raw.crop_production", "clean.crop_production", "mart.dim_district",
                         "mart.fact_crop_production", "mart.fact_dq", "dq.check_results"]}
        con.close()
        return out
    code, db_path = run_on(FIXTURES / "crop_small.csv", tmp_path)
    first = fingerprint(db_path)
    run_on(FIXTURES / "crop_small.csv", tmp_path)
    assert fingerprint(db_path) == first


# ---------------------------------------------------------------- decisions (Part B)

def test_missing_production_is_not_zero(built):
    r = fact_row(built, "ANANTAPUR", "Rice", 2010, "RABI")
    assert r.production_value is None or r.production_value != r.production_value
    assert "production_missing" in list(r.dq_flags) and not r.is_pricing_eligible


def test_scattered_zero_is_kept(built):
    r = fact_row(built, "KURNOOL", "Rice", 2010, "KHARIF")      # 1 zero in 13 rows for AP 2010
    assert "zero_production" in list(r.dq_flags) and r.is_pricing_eligible


def test_zero_batch_is_excluded(tmp_path):
    csv = tmp_path / "zeros.csv"
    csv.write_text("State_Name,District_Name,Crop_Year,Season,Crop,Area,Production\n"
                   "Haryana,HISAR,2002,Kharif,Rice,100,0\n"
                   "Haryana,HISAR,2002,Kharif,Maize,100,0\n"
                   "Haryana,HISAR,2002,Rabi,Wheat,100,300\n")
    code, db_path = run_on(csv, tmp_path)
    con = duckdb.connect(str(db_path), read_only=True)
    r = fact_row(con, "HISAR", "Rice", 2002, "KHARIF")
    assert "zero_production_batch" in list(r.dq_flags) and not r.is_pricing_eligible


def test_high_outlier_excluded_low_outlier_kept(built):
    high = fact_row(built, "ANANTAPUR", "Rice", 2014, "KHARIF")      # 250 t/ha
    assert {"yield_above_crop_max", "yield_high_vs_history"} <= set(high.dq_flags)
    assert not high.is_pricing_eligible
    low = fact_row(built, "ANANTAPUR", "Rice", 2015, "KHARIF")       # 0.3 t/ha: possible drought
    assert "yield_low_vs_history" in list(low.dq_flags) and low.is_pricing_eligible


def test_aggregates_and_mixed_units_excluded(built):
    assert not fact_row(built, "ANANTAPUR", "Total foodgrain", 2010, "KHARIF").is_pricing_eligible
    coco = fact_row(built, "ANANTAPUR", "Coconut", 2010, "WHOLE_YEAR")
    assert "unit_inconsistent" in list(coco.dq_flags) and not coco.is_pricing_eligible


def test_whole_year_overlap_flagged(built):
    assert "whole_year_overlap" in list(fact_row(built, "ANANTAPUR", "Rice", 2010, "WHOLE_YEAR").dq_flags)


def test_pricing_view_only_has_eligible_rows(built):
    n_view = built.execute("SELECT count(*) FROM mart.yield_series").fetchone()[0]
    n_elig = built.execute("SELECT count(*) FROM mart.fact_dq WHERE is_pricing_eligible").fetchone()[0]
    assert n_view == n_elig > 0


# ---------------------------------------------------------------- blocking behaviour

def test_missing_key_blocks(tmp_path):
    csv = tmp_path / "bad.csv"
    csv.write_text("State_Name,District_Name,Crop_Year,Season,Crop,Area,Production\n"
                   "Haryana,,2002,Kharif,Rice,100,200\n")
    code, _ = run_on(csv, tmp_path)
    assert code == 1


def test_unknown_season_blocks(tmp_path):
    csv = tmp_path / "season.csv"
    csv.write_text("State_Name,District_Name,Crop_Year,Season,Crop,Area,Production\n"
                   "Haryana,HISAR,2002,Monsoon,Rice,100,200\n")
    code, _ = run_on(csv, tmp_path)
    assert code == 1


def test_blocked_run_keeps_previous_version(tmp_path):
    """A blocking model-stage failure rolls back: the last good tables stay."""
    code, db_path = run_on(FIXTURES / "crop_small.csv", tmp_path)
    con = duckdb.connect(str(db_path)); before = con.execute("SELECT count(*) FROM mart.fact_dq").fetchone()[0]; con.close()
    always_fails = dq.Check("X99", "forced", "test", "always fails", "block", "none", "test", "SELECT 1 AS x")
    code, _ = run_on(FIXTURES / "crop_small.csv", tmp_path, checks=dq.CHECKS + [always_fails])
    assert code == 1
    con = duckdb.connect(str(db_path)); after = con.execute("SELECT count(*) FROM mart.fact_dq").fetchone()[0]; con.close()
    assert after == before


def test_every_check_has_rule_severity_action():
    assert len([c for c in dq.CHECKS if c.id.startswith("C")]) >= 8
    for c in dq.CHECKS:
        assert c.rule and c.why and c.severity in ("block", "warn") and c.action
