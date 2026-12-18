import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box

from src import geospatial as geo


def test_equal_area_agrees_with_geodesic():
    """1 x 1 degree at 20N is ~11,600 km2; projected and ellipsoidal areas must agree."""
    g = gpd.GeoDataFrame({"shapeID": ["a"]}, geometry=[box(78, 20, 79, 21)], crs=4326)
    info = geo.add_land_area(g)
    assert 11_400 < g.land_area_ha.iloc[0] / 100 < 11_800
    assert info["max_diff"] < 0.005


def test_area_in_degrees_is_meaningless():
    """The classic mistake: .area in EPSG:4326 returns square degrees (geopandas warns)."""
    with pytest.warns(UserWarning):
        assert gpd.GeoSeries([box(78, 20, 79, 21)], crs=4326).area.iloc[0] == pytest.approx(1.0)


def test_state_from_point_inside_with_nearest_fallback():
    adm1 = gpd.GeoDataFrame({"shapeName": ["West", "East"]}, geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)], crs=4326)
    adm2 = gpd.GeoDataFrame({"shapeID": ["d1", "d2", "island"], "shapeName": ["A", "B", "C"]},
                            geometry=[box(0.1, 0.1, 0.4, 0.4), box(1.2, 0.2, 1.8, 0.8), box(2.05, 0.4, 2.1, 0.5)], crs=4326)
    states, nearest = geo.assign_state(adm2, adm1)
    assert list(states) == ["West", "East", "East"] and nearest == ["C"]


def toy():
    names = ["Kancheepuram", "Korba", "Koriya", "Chittaurgarh", "Bilaspur"]
    adm2 = gpd.GeoDataFrame({"shapeID": [f"s{i}" for i in range(5)], "shapeName": names,
                             "state": ["Tamil Nādu", "Chhattisgarh", "Chhattisgarh", "Rajasthan", "Chhattisgarh"]},
                            geometry=[box(i, 0, i + 1, 1) for i in range(5)], crs=4326)
    crop = pd.DataFrame({"district_id": list("abcde"),
                         "state_name": ["TAMIL NADU", "CHHATTISGARH", "RAJASTHAN", "CHHATTISGARH", "HIMACHAL PRADESH"],
                         "district_name": ["KANCHIPURAM", "KOREA", "CHITTORGARH", "BILASPUR", "BILASPUR"]})
    return adm2, crop


def test_match_tiers_and_fuzzy_guard():
    adm2, crop = toy()
    aliases = pd.DataFrame(columns=["state_name", "crop_district", "boundary_district", "note"])
    m = geo.match_districts(crop, adm2, aliases).set_index("district_name", drop=False)
    assert m.loc["KANCHIPURAM", "method"] == "transliteration"
    assert m.loc["CHITTORGARH", "method"] == "fuzzy"
    # KOREA scores ~0.8 against Korba: must NOT be accepted
    assert pd.isna(m.loc["KOREA", "shapeID"]) and m.loc["KOREA", "reason"] == "near_miss_spelling"
    # BILASPUR matches only within its own state
    by_state = m.set_index("state_name")
    assert by_state.loc["CHHATTISGARH"].query("district_name == 'BILASPUR'").method.iloc[0] == "exact"
    assert pd.isna(by_state.loc["HIMACHAL PRADESH"].shapeID)


def test_alias_resolves_reviewed_case():
    adm2, crop = toy()
    aliases = pd.DataFrame([["CHHATTISGARH", "KOREA", "Koriya", "spelling"]],
                           columns=["state_name", "crop_district", "boundary_district", "note"])
    m = geo.match_districts(crop, adm2, aliases).set_index("district_name")
    assert m.loc["KOREA", "boundary_name"] == "Koriya" and m.loc["KOREA", "method"] == "alias"
