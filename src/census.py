"""
Census ACS integration (Phase 5).

Source: American Community Survey (ACS) 5-year estimates, 2020-2024 release, via the Census API.

Geography problem this module solves: the inspection data's census tracts use **2010** boundaries, but
current ACS data uses **2020** boundaries (~11% of restaurants sit in tracts that were split/renumbered).
We therefore place each restaurant inside its 2020 tract with a spatial join on latitude/longitude.

Usage (teammates do NOT need an API key: the pulled ACS tables are saved in data/external/ and committed):

    from src.census import load_restaurants_census
    rc = load_restaurants_census()      # restaurants table + tract_, zip_, boro_ demographic columns

Only whoever refreshes the ACS pull needs a key (free: https://api.census.gov/data/key_signup.html),
stored in the CENSUS_API_KEY environment variable or a one-line file `.census_api_key` in the repo root.
"""

from pathlib import Path
import io
import os
import zipfile

import numpy as np
import pandas as pd
import requests

from src.cleaning import REPO_ROOT, PROCESSED_DIR, BORO_COUNTY_FIPS, load_tables

ACS_YEAR = 2024  # ACS 5-year 2020-2024
EXTERNAL_DIR = REPO_ROOT / "data" / "external"
GEO_DIR = EXTERNAL_DIR / "geo"
TRACT_SHAPE_URL = "https://www2.census.gov/geo/tiger/TIGER2024/TRACT/tl_2024_36_tract.zip"
NYC_COUNTIES = list(BORO_COUNTY_FIPS.values())
COUNTY_TO_BORO = {v: k for k, v in BORO_COUNTY_FIPS.items()}

# ACS variable code -> readable name
ACS_VARIABLES = {
    "B01003_001E": "population",
    "B01002_001E": "median_age",
    "B19013_001E": "median_household_income",
    "B25064_001E": "median_gross_rent",
    "B17001_001E": "poverty_universe",
    "B17001_002E": "below_poverty",
    "B03002_001E": "race_total",
    "B03002_003E": "white_nh",
    "B03002_004E": "black_nh",
    "B03002_006E": "asian_nh",
    "B03002_012E": "hispanic",
    "B05002_001E": "nativity_total",
    "B05002_013E": "foreign_born",
    "B15003_001E": "edu_total_25plus",
    "B15003_022E": "edu_bachelors",
    "B15003_023E": "edu_masters",
    "B15003_024E": "edu_professional",
    "B15003_025E": "edu_doctorate",
    "B23025_003E": "civilian_labor_force",
    "B23025_005E": "unemployed",
}

# Columns that are analysis-ready (rates/medians) and get attached to restaurants
DEMOGRAPHIC_COLS = ["population", "median_age", "median_household_income", "median_gross_rent",
                    "poverty_rate", "pct_white_nh", "pct_black_nh", "pct_asian_nh", "pct_hispanic",
                    "pct_foreign_born", "pct_bachelors_plus", "unemployment_rate"]


# --------------------------------------------------------------------------------------------
# Census API pulls
# --------------------------------------------------------------------------------------------
def get_api_key() -> str:
    key = os.environ.get("CENSUS_API_KEY")
    key_file = REPO_ROOT / ".census_api_key"
    if not key and key_file.exists():
        key = key_file.read_text().strip()
    if not key:
        raise RuntimeError("No Census API key. Get one at https://api.census.gov/data/key_signup.html and "
                           "save it in a file named .census_api_key in the repo root.")
    return key


def fetch_acs(geo: str, year: int = ACS_YEAR) -> pd.DataFrame:
    """Pull ACS variables for 'tract', 'county' (= borough) or 'zcta' (zip code tabulation area)."""
    params = {"get": ",".join(["NAME"] + list(ACS_VARIABLES)), "key": get_api_key()}
    if geo == "tract":
        params.update({"for": "tract:*", "in": ["state:36", f"county:{','.join(NYC_COUNTIES)}"]})
    elif geo == "county":
        params.update({"for": f"county:{','.join(NYC_COUNTIES)}", "in": "state:36"})
    elif geo == "zcta":
        params.update({"for": "zip code tabulation area:*"})  # ZCTAs aren't nested in states; filter later
    else:
        raise ValueError(geo)

    resp = requests.get(f"https://api.census.gov/data/{year}/acs/acs5", params=params, timeout=120)
    resp.raise_for_status()
    rows = resp.json()
    df = pd.DataFrame(rows[1:], columns=rows[0])

    for code in ACS_VARIABLES:
        df[code] = pd.to_numeric(df[code], errors="coerce")
        df.loc[df[code] < 0, code] = np.nan  # Census uses -666666666 etc. for "not available"
    df = df.rename(columns=ACS_VARIABLES)

    if geo == "tract":
        df["geoid"] = df["state"] + df["county"] + df["tract"]
        df["boro"] = df["county"].map(COUNTY_TO_BORO)
    elif geo == "county":
        df["geoid"] = df["state"] + df["county"]
        df["boro"] = df["county"].map(COUNTY_TO_BORO)
    else:
        df["geoid"] = df["zip code tabulation area"]
        # Keep NYC-area zip prefixes only (100-104 = Manhattan/Bronx/SI, 110-116 = Queens/Brooklyn)
        df = df[df["geoid"].str[:3].isin(["100", "101", "102", "103", "104",
                                          "110", "111", "112", "113", "114", "116"])].copy()
    return add_rates(df)


def add_rates(df: pd.DataFrame) -> pd.DataFrame:
    """Turn raw counts into rates. Works on any geography, including summed (aggregated) counts."""
    def ratio(a, b):
        return df[a] / df[b].replace(0, np.nan)
    df["poverty_rate"] = ratio("below_poverty", "poverty_universe")
    df["pct_white_nh"] = ratio("white_nh", "race_total")
    df["pct_black_nh"] = ratio("black_nh", "race_total")
    df["pct_asian_nh"] = ratio("asian_nh", "race_total")
    df["pct_hispanic"] = ratio("hispanic", "race_total")
    df["pct_foreign_born"] = ratio("foreign_born", "nativity_total")
    df["edu_bachelors_plus"] = df[["edu_bachelors", "edu_masters", "edu_professional", "edu_doctorate"]].sum(axis=1)
    df["pct_bachelors_plus"] = ratio("edu_bachelors_plus", "edu_total_25plus")
    df["unemployment_rate"] = ratio("unemployed", "civilian_labor_force")
    return df


def load_acs(geo: str, refresh: bool = False) -> pd.DataFrame:
    """Load a cached ACS table from data/external/ (pulling it from the API first if needed)."""
    path = EXTERNAL_DIR / f"acs{ACS_YEAR}_{geo}.csv"
    if refresh or not path.exists():
        EXTERNAL_DIR.mkdir(parents=True, exist_ok=True)
        fetch_acs(geo).to_csv(path, index=False)
    return pd.read_csv(path, dtype={"geoid": str, "state": str, "county": str, "tract": str,
                                    "zip code tabulation area": str})


# --------------------------------------------------------------------------------------------
# Geography: place restaurants in 2020 tracts
# --------------------------------------------------------------------------------------------
def load_tract_shapes():
    """NYC 2020 census tract polygons (TIGER/Line). Downloaded automatically, no key needed."""
    import geopandas as gpd
    shp_dir = GEO_DIR / "tl_2024_36_tract"
    if not shp_dir.exists():
        resp = requests.get(TRACT_SHAPE_URL, timeout=300)
        resp.raise_for_status()
        zipfile.ZipFile(io.BytesIO(resp.content)).extractall(shp_dir)
    tracts = gpd.read_file(shp_dir)
    tracts = tracts[tracts["COUNTYFP"].isin(NYC_COUNTIES)]
    # Land area in square miles (ALAND is m^2) for population density
    tracts["land_sq_mi"] = tracts["ALAND"] / 2_589_988.11
    return tracts[["GEOID", "COUNTYFP", "land_sq_mi", "geometry"]]


def assign_2020_tracts(restaurants: pd.DataFrame, tracts) -> pd.Series:
    """Return each restaurant's 2020 tract GEOID (spatial join on lat/long, ID fallback otherwise)."""
    import geopandas as gpd
    has_xy = restaurants["latitude"].notna() & restaurants["longitude"].notna()
    pts = gpd.GeoDataFrame(
        restaurants.loc[has_xy, ["camis"]],
        geometry=gpd.points_from_xy(restaurants.loc[has_xy, "longitude"], restaurants.loc[has_xy, "latitude"]),
        crs="EPSG:4326",
    ).to_crs(tracts.crs)
    joined = gpd.sjoin(pts, tracts[["GEOID", "geometry"]], how="left", predicate="within")
    joined = joined[~joined.index.duplicated()]  # a point exactly on a boundary can match twice

    tract20 = pd.Series(pd.NA, index=restaurants.index, dtype="string")
    tract20.loc[joined.index] = joined["GEOID"].astype("string")

    # Fallback for restaurants without coordinates: keep the 2010 tract ID if it still exists in 2020
    valid_2020 = set(tracts["GEOID"])
    missing = tract20.isna() & restaurants["tract_geoid"].isin(valid_2020)
    tract20.loc[missing] = restaurants.loc[missing, "tract_geoid"]
    return tract20


# --------------------------------------------------------------------------------------------
# Merge
# --------------------------------------------------------------------------------------------
def build_restaurants_census(save: bool = True, verbose: bool = True) -> pd.DataFrame:
    _, _, restaurants = load_tables()
    tracts = load_tract_shapes()

    r = restaurants.copy()
    r["tract2020_geoid"] = assign_2020_tracts(r, tracts)

    # Tract level (finest; drives modeling). Add population density from the boundary file.
    acs_tract = load_acs("tract").merge(tracts[["GEOID", "land_sq_mi"]], left_on="geoid", right_on="GEOID")
    acs_tract["pop_density"] = acs_tract["population"] / acs_tract["land_sq_mi"].replace(0, np.nan)
    tract_cols = DEMOGRAPHIC_COLS + ["pop_density"]
    tract_table = acs_tract[tract_cols].add_prefix("tract_")
    tract_table["tract2020_geoid"] = acs_tract["geoid"]
    r = r.merge(tract_table, on="tract2020_geoid", how="left")

    # Citywide tract income quintile (1 = poorest fifth of tracts, 5 = richest), computed over tracts
    # (not restaurants) so each quintile is a fifth of NYC neighborhoods
    q = pd.qcut(acs_tract["median_household_income"], 5, labels=[1, 2, 3, 4, 5])
    r["tract_income_quintile"] = r["tract2020_geoid"].map(dict(zip(acs_tract["geoid"], q))).astype("Int64")

    # Zip level: ZCTA approximates the USPS zip code
    acs_zip = load_acs("zcta")
    r = r.merge(acs_zip[["geoid"] + DEMOGRAPHIC_COLS].add_prefix("zip_"),
                left_on="zipcode", right_on="zip_geoid", how="left").drop(columns=["zip_geoid"])

    # Borough level (county)
    acs_boro = load_acs("county")
    r = r.merge(acs_boro[["boro"] + DEMOGRAPHIC_COLS].add_prefix("boro_"),
                left_on="boro", right_on="boro_boro", how="left").drop(columns=["boro_boro"])

    # Readable neighborhood names for the 2010 NTA codes (e.g. BX01 -> Claremont-Bathgate)
    r = r.merge(load_nta_names(), on="nta", how="left")

    # Cuisine-adjusted score: restaurant's avg initial score minus its cuisine's citywide average.
    # +2 = "2 points worse than a typical restaurant of the same cuisine". Controls for cuisine mix.
    r["cuisine_adj_score"] = (r["avg_initial_score"]
                              - r.groupby("cuisine_description")["avg_initial_score"].transform("mean"))

    if verbose:
        n = len(r)
        print(f"restaurants:                      {n:,}")
        print(f"placed in a 2020 tract:           {r['tract2020_geoid'].notna().mean():.1%}")
        placed = r["tract2020_geoid"].notna()
        changed = (r.loc[placed, "tract2020_geoid"] != r.loc[placed, "tract_geoid"]).sum()
        print(f"  ...whose tract changed vs 2010: {changed:,}")
        print(f"with tract median income:         {r['tract_median_household_income'].notna().mean():.1%}")
        print(f"with zip (ZCTA) demographics:     {r['zip_median_household_income'].notna().mean():.1%}")
    if save:
        r.to_parquet(PROCESSED_DIR / "restaurants_census.parquet", index=False)
    return r


def load_restaurants_census(rebuild: bool = False) -> pd.DataFrame:
    path = PROCESSED_DIR / "restaurants_census.parquet"
    if rebuild or not path.exists():
        return build_restaurants_census()
    rc = pd.read_parquet(path)
    # Stale if built from pre-analysis-window tables, or older than the cleaned restaurants table
    restaurants_file = PROCESSED_DIR / "restaurants.parquet"
    if ("first_inspection_full" not in rc.columns
            or (restaurants_file.exists() and restaurants_file.stat().st_mtime > path.stat().st_mtime)):
        print("Cached restaurants_census is out of date -> rebuilding...")
        return build_restaurants_census()
    return rc


# --------------------------------------------------------------------------------------------
# Neighborhood names
# --------------------------------------------------------------------------------------------
def load_nta_names(refresh: bool = False) -> pd.DataFrame:
    """2010 NTA code -> name, from NYC Open Data ("New York City Population By NTA", swpk-hqdp)."""
    path = EXTERNAL_DIR / "nta2010_names.csv"
    if refresh or not path.exists():
        resp = requests.get("https://data.cityofnewyork.us/resource/swpk-hqdp.json",
                            params={"$select": "nta_code,nta_name", "$limit": 1000}, timeout=60)
        resp.raise_for_status()
        names = (pd.DataFrame(resp.json()).drop_duplicates("nta_code")
                   .rename(columns={"nta_code": "nta"}).sort_values("nta"))
        names.to_csv(path, index=False)
    return pd.read_csv(path, dtype=str)


# --------------------------------------------------------------------------------------------
# Area summaries: one row per borough / zip / neighborhood / tract, ready to plot
# --------------------------------------------------------------------------------------------
AREA_LEVELS = {
    # level: (grouping column in restaurants_census, demographic column prefix)
    "boro": ("boro", "boro_"),
    "zip": ("zipcode", "zip_"),
    "nta": ("nta", "tract_"),     # NTA demographics = average over its restaurants' tracts (see docs)
    "tract": ("tract2020_geoid", "tract_"),
}


def area_summary(level: str, min_restaurants: int = 1, with_geometry: bool = False):
    """
    One row per area with inspection metrics + Census demographics side by side.

    level: "boro", "zip", "nta" (neighborhood) or "tract"
    min_restaurants: drop areas with fewer scored restaurants (small areas give noisy averages;
                     30 is a sensible choice for zip / nta charts)
    with_geometry: return a GeoDataFrame ready for maps (boro, zip, tract only)

    See docs/data_dictionary.md for every column.
    """
    key, prefix = AREA_LEVELS[level]
    rc = load_restaurants_census()
    rc = rc[rc[key].notna()]

    g = rc.groupby(key)
    out = pd.DataFrame({
        "n_restaurants": g.size(),
        "n_scored": g["avg_initial_score"].count(),
        "avg_initial_score": g["avg_initial_score"].mean(),
        "median_initial_score": g["avg_initial_score"].median(),
        "pct_initial_A": g["pct_initial_A"].mean(),
        "pct_graded_A": g["pct_graded_A"].mean(),
        "avg_critical_per_initial": g["avg_initial_critical"].mean(),
        "cuisine_adj_score": g["cuisine_adj_score"].mean(),
        "pct_chain": g["is_chain"].mean(),
        "closure_rate": g["n_closures"].sum() / g["n_inspections"].sum(),
        "top_cuisine": g["cuisine_description"].agg(lambda s: s.mode().iat[0] if s.notna().any() else None),
    })

    demo_cols = [prefix + c for c in DEMOGRAPHIC_COLS] + (["tract_pop_density"] if prefix == "tract_" else [])
    if level == "nta":
        # Restaurant-weighted average of tract values. Population is dropped: an average of tract
        # populations is not the neighborhood's population and would be misleading.
        demo_cols = [c for c in demo_cols if c != "tract_population"]
        demo = g[demo_cols].mean()
        out = out.join(demo).join(rc.groupby(key)[["nta_name", "boro"]].first())
    else:
        out = out.join(g[demo_cols].first())
        if level != "boro":
            out = out.join(g[["boro"]].first())
    out.columns = [c.replace(prefix, "", 1) if c.startswith(prefix) else c for c in out.columns]

    out = out[out["n_scored"] >= min_restaurants].reset_index()
    if level == "tract":
        out = out.rename(columns={"tract2020_geoid": "tract_geoid"})

    if with_geometry:
        import geopandas as gpd
        shapes = load_map_shapes(level)
        join_key = {"boro": "boro", "zip": "zipcode", "tract": "tract_geoid"}[level]
        out = gpd.GeoDataFrame(shapes.merge(out, on=join_key, how="inner"), crs=shapes.crs)
    return out


# --------------------------------------------------------------------------------------------
# Map shapes (small NYC-only GeoJSON files, committed to the repo)
# --------------------------------------------------------------------------------------------
MAP_DIR = EXTERNAL_DIR / "geo_nyc"
CB_TRACT_URL = "https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_36_tract_500k.zip"
CB_ZCTA_URL = "https://www2.census.gov/geo/tiger/GENZ2020/shp/cb_2020_us_zcta520_500k.zip"


def load_map_shapes(level: str):
    """GeoDataFrame of NYC boroughs, zips (ZCTAs) or 2020 tracts, clipped to the shoreline for maps."""
    import geopandas as gpd
    files = {"boro": "nyc_boroughs.geojson", "zip": "nyc_zips.geojson", "tract": "nyc_tracts.geojson"}
    path = MAP_DIR / files[level]
    if not path.exists():
        build_map_files()
    return gpd.read_file(path)


def _read_zipped_shapefile(url: str, cache_name: str):
    import geopandas as gpd
    dest = GEO_DIR / cache_name
    if not dest.exists():
        resp = requests.get(url, timeout=600)
        resp.raise_for_status()
        zipfile.ZipFile(io.BytesIO(resp.content)).extractall(dest)
    return gpd.read_file(dest)


def build_map_files() -> None:
    """One-time build of the NYC map files from Census cartographic boundary files (no key needed)."""
    MAP_DIR.mkdir(parents=True, exist_ok=True)
    tol = 0.0001  # ~10 m simplification: keeps files small, invisible at city scale

    tracts = _read_zipped_shapefile(CB_TRACT_URL, "cb_2024_36_tract_500k")
    tracts = tracts[tracts["COUNTYFP"].isin(NYC_COUNTIES)].to_crs("EPSG:4326")
    tracts = tracts.assign(tract_geoid=tracts["GEOID"], boro=tracts["COUNTYFP"].map(COUNTY_TO_BORO))
    tracts = tracts[tracts["ALAND"] > 0][["tract_geoid", "boro", "geometry"]]  # drop water-only tracts

    boros = tracts.dissolve(by="boro").reset_index()[["boro", "geometry"]]
    nyc = boros.union_all()

    zips = _read_zipped_shapefile(CB_ZCTA_URL, "cb_2020_us_zcta520_500k").to_crs("EPSG:4326")
    zips = zips[zips.representative_point().within(nyc)]
    zips = zips.assign(zipcode=zips["ZCTA5CE20"])[["zipcode", "geometry"]]

    for gdf, name in [(boros, "nyc_boroughs"), (zips, "nyc_zips"), (tracts, "nyc_tracts")]:
        gdf = gdf.copy()
        gdf["geometry"] = gdf.geometry.simplify(tol, preserve_topology=True)
        gdf.to_file(MAP_DIR / f"{name}.geojson", driver="GeoJSON", COORDINATE_PRECISION=5)


if __name__ == "__main__":
    build_restaurants_census()
