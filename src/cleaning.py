"""Clean layer, plus the name-normalisation helpers shared with geospatial matching."""
import re
import unicodedata

import duckdb

from . import database as db


def build_clean(con: duckdb.DuckDBPyConnection) -> int:
    """Typed, tidied copy of raw: one row per raw row (sql/transformations.sql @clean)."""
    db.run_sql_step(con, "transformations.sql", "clean")
    return con.execute("SELECT count(*) FROM clean.crop_production").fetchone()[0]


def norm_name(s) -> str:
    """Comparison key for place names: 'Bihār' -> 'BIHAR', 'North-Goa District' -> 'NORTH GOA'.
    (The SQL macro clean.norm_name does the simpler whitespace/case part for crop-data keys.)"""
    if s is None:
        return ""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()   # strip accents
    s = re.sub(r"[^A-Z0-9 ]", " ", s.upper().replace("&", " AND "))
    s = re.sub(r"\bDISTRICT\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


# Common romanisation variants in Indian place names (KANCHIPURAM/KANCHEEPURAM, HOOGHLY/HUGLI)
TRANSLIT = [("AA", "A"), ("EE", "I"), ("OO", "U"), ("W", "V"), ("Y", "I"), ("TH", "T"), ("DH", "D"),
            ("BH", "B"), ("KH", "K"), ("GH", "G"), ("PH", "F"), ("SH", "S"), ("Z", "J"), ("Q", "K")]


def squash(s) -> str:
    """Looser key: no spaces, transliteration variants folded, doubled letters collapsed."""
    s = norm_name(s).replace(" ", "")
    for a, b in TRANSLIT:
        s = s.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", s)
