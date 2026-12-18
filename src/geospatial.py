"""Part C: attach crop districts to boundary polygons, compute land area in an
equal-area projection, check reported crop area against it, and build the
district rice-yield layer and map.
"""
import difflib
from pathlib import Path

import duckdb
import geopandas as gpd
import matplotlib
import pandas as pd
from pyproj import Geod
from shapely.validation import make_valid

from . import database as db
from .cleaning import norm_name, squash

matplotlib.use("Agg")                      # write PNGs without needing a screen
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

# Albers Equal Area centred on India: areas in m², correct everywhere in the country.
# (EPSG:4326 .area gives square degrees; Web Mercator inflates area.)
INDIA_ALBERS = "+proj=aea +lat_0=22 +lon_0=82 +lat_1=12 +lat_2=32 +datum=WGS84 +units=m"

FUZZY_MIN, FUZZY_GAP = 0.85, 0.05          # accept a fuzzy match only if good AND clearly best
STATE_ALIAS = {"DADRA AND NAGAR HAVELI": "DADRA AND NAGAR HAVELI AND DAMAN AND DIU"}  # merged UT, 2020
RICE_YEARS = (2010, 2014)

# Districts in the boundary file that lost territory to a new district during or after
# 1997-2015 (polygon = today's smaller district). Used only to explain the area check.
KNOWN_SPLITS = {
    "Firozpur": "Fazilka (2011)", "Durg": "Balod, Bemetara (2012)", "Raipur": "Baloda Bazar, Gariaband (2012)",
    "Faridabad": "Palwal (2008)", "Gurgaon": "Mewat/Nuh (2005)", "Amritsar": "Tarn Taran (2006)",
    "Sangrur": "Barnala (2006)", "Moradabad": "Sambhal (2011)", "Shajapur": "Agar Malwa (2013)",
    "Karimnagar": "Jagtial, Peddapalli, Rajanna Sircilla (2016)",
    "Mahabubnagar": "Wanaparthy, Nagarkurnool, Jogulamba Gadwal (2016)", "Medak": "Siddipet, Sangareddy (2016)",
    "Warangal (R) + Warangal (U)": "Jangaon, Jayashankar, Mahabubabad (2016)",
}


# --------------------------------------------------------------------------- 1. boundaries

def load_boundaries():
    adm1 = gpd.read_file(db.ADM1_FILE)
    adm2 = gpd.read_file(db.ADM2_FILE)
    info = {}
    for name, g in (("adm1", adm1), ("adm2", adm2)):
        bad = ~g.is_valid
        info[f"{name}_features"], info[f"{name}_invalid"] = len(g), int(bad.sum())
        info[f"{name}_multipart"] = int((g.geom_type == "MultiPolygon").sum())
        g.loc[bad, "geometry"] = g.loc[bad, "geometry"].apply(make_valid)
    adm2["state"], info["state_by_nearest"] = assign_state(adm2, adm1)
    return adm1, adm2, info


def assign_state(adm2, adm1):
    """ADM2 has no state column. Use the state polygon containing a point that is
    guaranteed to lie inside each district; fall back to the nearest state (needed for
    Lakshadweep, whose simplified island outlines don't overlap in the two files)."""
    pts = gpd.GeoDataFrame(adm2[["shapeID"]], geometry=adm2.representative_point(), crs=adm2.crs)
    j = gpd.sjoin(pts, adm1[["shapeName", "geometry"]], predicate="within", how="left")
    state = j.drop_duplicates("shapeID").set_index("shapeID")["shapeName"].reindex(adm2.shapeID)
    missing = state[state.isna()].index
    if len(missing):
        near = gpd.sjoin_nearest(adm2[adm2.shapeID.isin(missing)][["shapeID", "geometry"]].to_crs(INDIA_ALBERS),
                                 adm1[["shapeName", "geometry"]].to_crs(INDIA_ALBERS))
        state.update(near.drop_duplicates("shapeID").set_index("shapeID")["shapeName"])
    names = adm2.loc[adm2.shapeID.isin(missing), "shapeName"].tolist()
    return state.values, names


def add_land_area(adm2):
    """Hectares from the equal-area projection, cross-checked against the geodesic
    area on the WGS84 ellipsoid (a method that uses no projection at all)."""
    adm2["land_area_ha"] = adm2.to_crs(INDIA_ALBERS).area / 10_000
    geod = Geod(ellps="WGS84")
    geodesic = adm2.geometry.apply(lambda g: abs(geod.geometry_area_perimeter(g)[0]) / 10_000)
    rel = ((adm2.land_area_ha - geodesic).abs() / geodesic)
    return {"total_km2": adm2.land_area_ha.sum() / 100, "max_diff": rel.max(), "median_diff": rel.median()}


# Name keys (norm_name, squash) live in cleaning.py: the same rules clean the crop data.


# --------------------------------------------------------------------------- 3. matching

def merge_split_districts(adm2, aliases):
    """Karbi Anglong and Warangal were split after 2015; the crop data reports the parent.
    Dissolve the children (listed as 'A;B' in the alias file) back into one polygon."""
    for spec in aliases.loc[aliases.boundary_district.str.contains(";"), "boundary_district"]:
        kids = adm2[adm2.shapeName.isin(spec.split(";"))]
        parent = kids.dissolve().assign(shapeName=spec.replace(";", " + "),
                                        shapeID="merged:" + "+".join(sorted(kids.shapeID)),
                                        state=kids.state.iloc[0])
        adm2 = pd.concat([adm2.drop(kids.index), parent[adm2.columns]], ignore_index=True)
    return gpd.GeoDataFrame(adm2, geometry="geometry", crs=4326)


def match_districts(crop, adm2, aliases, use_alias=True):
    """Tiers, strictest first; a district stops at the first tier that matches.
    alias (reviewed by hand) > exact > transliteration > fuzzy (within state) > exact elsewhere."""
    adm2 = adm2.assign(state_key=adm2.state.map(norm_name), name_key=adm2.shapeName.map(norm_name),
                       squash=adm2.shapeName.map(squash))
    by_state, national = dict(tuple(adm2.groupby("state_key"))), adm2.name_key.value_counts()
    crop_names = crop.district_name.map(norm_name).value_counts()     # BILASPUR is in 2 states
    alias = {(r.state_name, r.crop_district): norm_name(r.boundary_district.replace(";", " + "))
             for r in aliases.itertuples()} if use_alias else {}

    def hit(row, method, score=1.0):
        return dict(shapeID=row.shapeID, boundary_name=row.shapeName, method=method, score=score,
                    best_candidate=None, reason=None)

    def one(r):
        cands = by_state.get(norm_name(STATE_ALIAS.get(r.state_name, r.state_name)))
        key, best, best_score = norm_name(r.district_name), None, None
        if cands is not None:
            if (r.state_name, r.district_name) in alias:
                a = cands[cands.name_key == alias[(r.state_name, r.district_name)]]
                if len(a) == 1:
                    return hit(a.iloc[0], "alias")
            for col, val, method in (("name_key", key, "exact"), ("squash", squash(r.district_name), "transliteration")):
                m = cands[cands[col] == val]
                if len(m) == 1:
                    return hit(m.iloc[0], method)
            scores = cands.squash.map(lambda s: difflib.SequenceMatcher(None, squash(r.district_name), s).ratio())
            top = scores.sort_values(ascending=False)
            gap = top.iloc[0] - (top.iloc[1] if len(top) > 1 else 0)
            if top.iloc[0] >= FUZZY_MIN and gap >= FUZZY_GAP:
                return hit(cands.loc[top.index[0]], "fuzzy", round(top.iloc[0], 3))
            best, best_score = cands.loc[top.index[0], "shapeName"], round(top.iloc[0], 3)
        # e.g. KARGIL: J&K in the crop data, Ladakh in the boundaries. Only safe when the
        # name is unique on BOTH sides, otherwise a same-named district elsewhere is taken.
        if national.get(key, 0) == 1 and crop_names.get(key, 0) == 1:
            return hit(adm2[adm2.name_key == key].iloc[0], "exact_other_state")
        reason = ("state_not_in_boundaries" if cands is None else
                  "near_miss_spelling" if best_score >= 0.7 else "renamed_or_new_district")
        return dict(shapeID=None, boundary_name=None, method=None, score=best_score,
                    best_candidate=best, reason=reason)

    return pd.concat([crop.reset_index(drop=True), pd.DataFrame([one(r) for r in crop.itertuples()])], axis=1)


RESOLUTION = {
    "near_miss_spelling": "Spelling variant. Confirm the candidate by eye, then add the pair to sql/seeds/district_alias.csv.",
    "renamed_or_new_district": "Renamed, or carved out of / merged into another district. Look up its history in "
                               "India's Local Government Directory (LGD) and add a 1:1 alias for a rename, or a "
                               "'child1;child2' alias to dissolve a later split back into the parent.",
    "state_not_in_boundaries": "Add the state spelling to STATE_ALIAS.",
    "territory_changed_after_data": "Name matches, but today's polygon is smaller: part of the district was carved "
                                    "out after/while the crop data was collected, so crop area is divided by too small "
                                    "a land area. Fix with an LGD lineage table: per year, dissolve the children back "
                                    "into the parent as it existed then. Yield is unaffected (it needs no polygon).",
}


# --------------------------------------------------------------------------- 4. plausibility

def area_plausibility(con, adm2):
    """Gross reported crop area per polygon-year vs land area. Double cropping makes
    >1 possible (India's cropping intensity is ~1.4, Punjab ~1.9); >2 is implausible."""
    con.register("land", pd.DataFrame(adm2[["shapeID", "shapeName", "state", "land_area_ha"]]))
    df = con.execute("""
        WITH rows AS (
            SELECT m.shapeID, f.crop_year, f.area_ha
            FROM mart.fact_crop_production f
            JOIN mart.dim_crop c USING (crop_id)
            JOIN mart.fact_dq q USING (district_id, crop_year, season_code, crop_id)
            JOIN geo.district_match m USING (district_id)
            WHERE m.shapeID IS NOT NULL AND f.area_ha > 0
              AND NOT c.is_aggregate                                   -- totals would double count
              AND NOT (f.season_code = 'WHOLE_YEAR'                    -- so would Whole Year + seasons
                       AND list_contains(q.dq_flags, 'whole_year_overlap')))
        SELECT r.shapeID, l.shapeName, l.state, r.crop_year,
               sum(r.area_ha) AS gross_crop_area_ha, any_value(l.land_area_ha) AS land_area_ha,
               sum(r.area_ha) / any_value(l.land_area_ha) AS ratio
        FROM rows r JOIN land l USING (shapeID) GROUP BY ALL ORDER BY ratio DESC""").df()
    df["band"] = pd.cut(df.ratio, [0, 1, 2, float("inf")], labels=["<=1 normal", "1-2 multiple cropping", ">2 implausible"])
    con.execute("CREATE OR REPLACE TABLE geo.area_plausibility AS SELECT * EXCLUDE (band), CAST(band AS VARCHAR) AS band FROM df")
    return df


# --------------------------------------------------------------------------- 5. rice layer + map

def rice_layer(con, adm2):
    """Area-weighted mean = total production / total area across seasons and years,
    so a small Summer crop doesn't count as much as the main Kharif crop."""
    y0, y1 = RICE_YEARS
    agg = con.execute(f"""
        SELECT m.shapeID,
               sum(f.production_t) / sum(f.area_ha)           AS rice_yield_t_ha,
               sum(f.area_ha) / count(DISTINCT f.crop_year)   AS rice_area_ha_per_year,
               count(DISTINCT f.crop_year)                    AS n_years,
               string_agg(DISTINCT d.district_name, ', ')     AS source_districts,
               string_agg(DISTINCT m.method, ', ')            AS match_method
        FROM mart.fact_crop_production f
        JOIN mart.dim_crop c USING (crop_id)
        JOIN mart.dim_district d USING (district_id)
        JOIN mart.fact_dq q USING (district_id, crop_year, season_code, crop_id)
        JOIN geo.district_match m USING (district_id)
        WHERE c.crop_name = 'Rice' AND f.crop_year BETWEEN {y0} AND {y1}
          AND q.is_pricing_eligible AND m.shapeID IS NOT NULL
          AND NOT (f.season_code = 'WHOLE_YEAR' AND list_contains(q.dq_flags, 'whole_year_overlap'))
        GROUP BY 1""").df()
    layer = adm2[["shapeID", "shapeName", "state", "land_area_ha", "geometry"]].merge(agg, on="shapeID", how="left")
    layer["n_years"] = layer.n_years.fillna(0).astype(int)
    return gpd.GeoDataFrame(layer.rename(columns={"shapeName": "district"}), geometry="geometry", crs=4326)


def rice_map(layer, adm1, path):
    ramp = ["#b6d5f8", "#6aabf1", "#338ced", "#1b64be", "#0e3d7e"]       # one hue, light = low
    bins, labels = [0, 1.5, 2.0, 2.5, 3.0, 99], ["< 1.5", "1.5 - 2.0", "2.0 - 2.5", "2.5 - 3.0", ">= 3.0"]
    lay, states = layer.to_crs(INDIA_ALBERS), adm1.to_crs(INDIA_ALBERS)
    cls = pd.cut(lay.rice_yield_t_ha, bins, labels=False, right=False)
    fig, ax = plt.subplots(figsize=(9, 10), dpi=150)
    lay[cls.isna()].plot(ax=ax, color="#e6e6e6", edgecolor="white", linewidth=0.2, hatch="////")
    for i, colour in enumerate(ramp):
        if (cls == i).any():
            lay[cls == i].plot(ax=ax, color=colour, edgecolor="white", linewidth=0.2)
    states.boundary.plot(ax=ax, color="#555555", linewidth=0.5)
    handles = [Patch(facecolor=c, label=l) for c, l in zip(ramp, labels)]
    handles.append(Patch(facecolor="#e6e6e6", edgecolor="#999999", hatch="////", label=f"No data ({int(cls.isna().sum())} districts)"))
    ax.legend(handles=handles, title="Rice yield, t/ha", loc="lower left", frameon=False, fontsize=9)
    ax.set_title(f"Average rice yield by district, {RICE_YEARS[0]}-{RICE_YEARS[1]}", loc="left", fontsize=13)
    ax.text(0, 1.0, f"Area-weighted: total production / total area across seasons. "
                    f"{int(cls.notna().sum())} districts with data.", transform=ax.transAxes, fontsize=8.5,
            color="#555555", va="bottom")
    ax.text(0, -0.02, "Source: Crop Production in India (data.gov.in via Kaggle); geoBoundaries IND ADM1/ADM2. "
                      "Albers equal-area projection.", transform=ax.transAxes, fontsize=7, color="#777777", va="top")
    ax.set_axis_off(); fig.tight_layout(); fig.savefig(path, facecolor="white"); plt.close(fig)


# --------------------------------------------------------------------------- 6. run all of Part C

def crop_districts(con):
    return con.execute("""
        SELECT d.district_id, s.state_name, d.district_name, count(*) AS n_rows,
               min(f.crop_year) AS first_year, max(f.crop_year) AS last_year
        FROM mart.dim_district d JOIN mart.dim_state s USING (state_id)
        JOIN mart.fact_crop_production f USING (district_id) GROUP BY ALL ORDER BY 2, 3""").df()


def unmatched_table(auto, final, plaus):
    """unmatched_districts.csv holds two kinds of failure:
    1. districts that names alone could not match, with how each was resolved;
    2. districts that matched by name but whose territory has since shrunk
       (median crop area > 2x today's land area)."""
    fails = auto[auto.shapeID.isna()].drop(columns=["boundary_name"]).merge(
        final[["district_id", "boundary_name"]], on="district_id")
    fails["status"] = fails.boundary_name.map(lambda b: f"resolved by alias -> {b}" if isinstance(b, str) else "open")
    med = plaus.groupby("shapeID").ratio.median()
    terr = final[final.shapeID.isin(med[med > 2].index)].assign(
        reason="territory_changed_after_data", status="open", best_candidate=lambda d: d.boundary_name,
        score=lambda d: d.shapeID.map(med).round(2))
    cols = ["state_name", "district_name", "n_rows", "first_year", "last_year", "reason",
            "best_candidate", "score", "status"]
    out = pd.concat([fails[cols], terr[cols]], ignore_index=True)
    out["resolution"] = out.reason.map(RESOLUTION)
    return out.rename(columns={"score": "match_score_or_area_ratio"})


def run(con, reports_dir: Path, outputs_dir: Path) -> dict:
    """Part C end to end. Writes geo.* tables, unmatched_districts.csv, the GeoPackage and
    the PNG; returns the numbers the report needs."""
    adm1, adm2, info = load_boundaries()
    aliases = pd.read_csv(db.REFERENCE_DIR / "district_alias.csv")
    adm2 = merge_split_districts(adm2, aliases)
    area = add_land_area(adm2)          # after the merge: a dissolved polygon needs its own area

    crop = crop_districts(con)
    auto = match_districts(crop, adm2, aliases, use_alias=False)   # what names alone achieve
    final = match_districts(crop, adm2, aliases)                    # with the reviewed aliases
    con.register("final_df", final)
    con.execute("CREATE OR REPLACE TABLE geo.district_match AS SELECT * FROM final_df")
    con.unregister("final_df")

    plaus = area_plausibility(con, adm2)
    unmatched = unmatched_table(auto, final, plaus)
    unmatched.to_csv(reports_dir / "unmatched_districts.csv", index=False)

    layer = rice_layer(con, adm2)
    gpkg = outputs_dir / "district_yields.gpkg"
    gpkg.unlink(missing_ok=True)        # overwrite, never append: reruns stay identical
    layer.to_file(gpkg, layer="rice_yield_2010_2014", driver="GPKG")
    rice_map(layer, adm1, outputs_dir / "rice_yield_map.png")

    return dict(info=info, area=area, auto=auto, final=final, unmatched=unmatched,
                plaus=plaus, layer=layer)


def report_section(g: dict, md) -> str:
    """The geospatial part of dq_report.md."""
    n = len(g["final"])
    auto_n, fin_n = int(g["auto"].shapeID.notna().sum()), int(g["final"].shapeID.notna().sum())
    rows_total = int(g["final"].n_rows.sum())
    info, area, plaus, layer = g["info"], g["area"], g["plaus"], g["layer"]
    methods = g["final"].method.fillna("unmatched").value_counts().rename_axis("method").reset_index(name="districts")
    reasons = g["unmatched"].reason.value_counts().rename_axis("reason").reset_index(name="districts")
    bands = plaus.groupby("band", observed=False).size().rename("district-years").reset_index()
    over = plaus[plaus.ratio > 2]
    n_over, n_split = len(over), int(over.shapeName.isin(KNOWN_SPLITS).sum())
    split_tbl = (over[over.shapeName.isin(KNOWN_SPLITS)].groupby("shapeName").size()
                 .rename("years > 2x").reset_index().sort_values("years > 2x", ascending=False)
                 .assign(**{"lost territory to": lambda d: d.shapeName.map(KNOWN_SPLITS)}))
    return f"""## Geospatial (Part C)

Boundaries: geoBoundaries IND, simplified: {info['adm1_features']} states/UTs, {info['adm2_features']} districts,
{info['adm1_invalid'] + info['adm2_invalid']} invalid geometries, {info['adm2_multipart']} multi-part districts (islands).
The boundaries are newer than the crop data (they include districts created in 2016-2018).
State assigned by a point inside each district; by nearest state for: {', '.join(info['state_by_nearest']) or 'none'}
(the two simplified files don't overlap around its islands).

### Match rate

- Automatic (names only): **{auto_n} of {n} districts ({auto_n / n:.1%})**
- With the hand-reviewed alias table `data/reference/district_alias.csv`: **{fin_n} of {n} ({fin_n / n:.1%})**, covering {rows_total:,} crop rows

{md(methods)}
Failures, each with reason, status and resolution in `reports/unmatched_districts.csv`:

{md(reasons)}
### Land area

Albers Equal Area projection centred on India, in hectares. Sum of districts {area['total_km2']:,.0f} km²
(official ≈ 3,287,000 km², which includes claimed territory; simplified coastlines lose a little).
Independent check against geodesic area on the WGS84 ellipsoid: max difference {area['max_diff']:.4%}.

### Is reported crop area plausible?

Gross crop area per district-year (aggregate crops and duplicate Whole Year rows removed) / land area.
Double cropping makes ratios above 1 possible; above 2 is not.

{md(bands)}
Highest district-years:

{md(plaus.head(8)[['shapeName', 'state', 'crop_year', 'gross_crop_area_ha', 'land_area_ha', 'ratio']])}
**What this shows.** Of {n_over:,} district-years above 2x, **{n_split:,} ({n_split / max(n_over, 1):.0%}) belong to
districts that lost territory to a new district during or after 1997-2015**:

{md(split_tbl, 70)}
The crop figures describe the old, larger district; the polygon is today's smaller one. That is a boundary-vintage
problem, not bad crop data, and name matching (100%) could not reveal it. Yields are unaffected (a ratio needs no
polygon); area-based uses of these districts need an LGD lineage table. The remaining {n_over - n_split} are single
years in other districts plus tiny UT enclaves (Mahe, Karaikal), whose simplified polygons lose much of their area.

### Rice yield layer

`outputs/district_yields.gpkg`, layer `rice_yield_2010_2014`: one feature per polygon, {int(layer.rice_yield_t_ha.notna().sum())}
with a rice yield (area-weighted: total production / total area across seasons and years, pricing-eligible rows only).
Map: `outputs/rice_yield_map.png`.
"""
