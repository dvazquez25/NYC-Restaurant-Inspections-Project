"""
Shared cleaning pipeline for the NYC DOHMH Restaurant Inspection dataset.

Everyone on the team should load data through this module so we all analyze identical tables:

    import sys; sys.path.insert(0, "..")          # from inside notebooks/
    from src.cleaning import load_tables
    violations, inspections, restaurants = load_tables()

The raw file has ONE ROW PER VIOLATION. This module produces three tables at different grains:

    violations   one row per violation cited          -> text mining, top codes, critical rates
    inspections  one row per inspection visit         -> grades, scores, closures, time trends
    restaurants  one row per restaurant (CAMIS)       -> modeling target + restaurant features
"""

from pathlib import Path
import re

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_PATH = REPO_ROOT / "data" / "raw" / "nyc_rest_inspection_08_31_26.csv"
PROCESSED_DIR = REPO_ROOT / "data" / "processed"

# Key that uniquely identifies one inspection visit. (A restaurant can receive two different
# inspection types on the same day, e.g. a cycle inspection plus a smoke-free-air check.)
INSPECTION_KEY = ["camis", "inspection_date", "inspection_type"]

INITIAL_CYCLE = "Cycle Inspection / Initial Inspection"
RE_INSPECTION_CYCLE = "Cycle Inspection / Re-inspection"

# NYC grade cut-offs (lower score = fewer/less severe violations = better)
GRADE_A_MAX = 13
GRADE_B_MAX = 27

# Census tract -> full 11-digit GEOID needs the county FIPS code for each borough (state FIPS 36 = NY)
BORO_COUNTY_FIPS = {
    "Manhattan": "061",
    "Bronx": "005",
    "Brooklyn": "047",
    "Queens": "081",
    "Staten Island": "085",
}

SEASONS = {12: "Winter", 1: "Winter", 2: "Winter",
           3: "Spring", 4: "Spring", 5: "Spring",
           6: "Summer", 7: "Summer", 8: "Summer",
           9: "Fall", 10: "Fall", 11: "Fall"}

CHAIN_MIN_LOCATIONS = 5  # a normalized business name appearing at >= this many restaurants = chain

# Analysis window start. Pre-2023 rows are only the retained history of still-active restaurants
# (~5% of inspections, thin and survivor-biased: coverage ramps up through 2022). Every table, and
# every restaurant-level target, is built from inspections on or after this date. The data runs
# through 2026-08-25 (snapshot of 08/31/26), so no end cutoff is applied here.
ANALYSIS_START = pd.Timestamp("2023-01-01")


# --------------------------------------------------------------------------------------------
# Step 1: load + row-level cleaning
# --------------------------------------------------------------------------------------------
def load_raw(path: Path = RAW_PATH) -> pd.DataFrame:
    """Read the raw CSV with every column as text, so zip codes / tracts keep leading zeros."""
    return pd.read_csv(path, dtype=str)


def clean_raw(raw: pd.DataFrame, verbose: bool = True) -> tuple[pd.DataFrame, list[tuple[str, int]]]:
    """Row-level cleaning. Returns (clean violation-level frame, log of row counts per step)."""
    log = [("raw rows", len(raw))]
    df = raw.copy()

    # Consistent snake_case column names
    df.columns = [re.sub(r"\W+", "_", c.strip().lower()).strip("_") for c in df.columns]

    # 1. Drop placeholder rows: 01/01/1900 means the restaurant has not been inspected yet
    df = df[df["inspection_date"] != "01/01/1900"]
    log.append(("drop 01/01/1900 placeholder (not yet inspected)", len(df)))

    # 2. BORO == "0" means the address failed to geocode (no coordinates / tract). Some are real NYC
    #    zips (e.g. 10075), others are NJ / Long Island. Recover the borough from the zip code using the
    #    borough most often seen with that zip elsewhere in the data; drop the rest (outside NYC).
    valid = df["boro"].isin(BORO_COUNTY_FIPS.keys())
    zip_to_boro = (df[valid].groupby("zipcode")["boro"]
                   .agg(lambda s: s.value_counts().index[0]))
    df.loc[~valid, "boro"] = df.loc[~valid, "zipcode"].map(zip_to_boro)
    log.append(("  (boro = 0 rows recovered from zip code)", int(df.loc[~valid, "boro"].notna().sum())))
    df = df[df["boro"].isin(BORO_COUNTY_FIPS.keys())]
    log.append(("drop boro = 0 rows whose zip is outside NYC", len(df)))

    # 3. Drop exact duplicate rows
    df = df.drop_duplicates()
    log.append(("drop exact duplicate rows", len(df)))

    # 4. Types
    for c in ["inspection_date", "grade_date", "record_date"]:
        df[c] = pd.to_datetime(df[c], format="%m/%d/%Y", errors="coerce")
    df["score"] = pd.to_numeric(df["score"], errors="coerce")
    for c in ["latitude", "longitude"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").replace(0, np.nan)  # 0,0 = missing geocode

    # 5. Split inspection type into program ("Cycle Inspection") and visit ("Initial Inspection")
    split = df["inspection_type"].str.split(" / ", n=1, expand=True)
    df["inspection_program"] = split[0]
    df["inspection_visit"] = split[1]

    # 6. Census GEOID (state + county + tract) for joining ACS demographics later
    df["tract_geoid"] = np.where(
        df["census_tract"].notna(),
        "36" + df["boro"].map(BORO_COUNTY_FIPS) + df["census_tract"].fillna(""),
        None,
    )

    # 7. Keep only the analysis window (2023 onward; see ANALYSIS_START for the reasoning).
    #    The window limits which inspections we ANALYZE, not what we know about a restaurant's past,
    #    so two history facts are taken from the full record first (e.g. a restaurant whose pre-permit
    #    visit was in Dec 2022 is still "new" in 2023; Phase 4 relies on this flag).
    by_camis = df.groupby("camis")
    df["first_inspection_full"] = by_camis["inspection_date"].transform("min")
    df["had_prepermit"] = (df["inspection_program"].str.startswith("Pre-permit", na=False)
                           .groupby(df["camis"]).transform("any"))
    df = df[df["inspection_date"] >= ANALYSIS_START]
    log.append((f"drop inspections before {ANALYSIS_START.date()} (analysis window)", len(df)))

    if verbose:
        for step, n in log:
            print(f"{n:>9,}  {step}")
    return df, log


# --------------------------------------------------------------------------------------------
# Step 2: build the three analysis tables
# --------------------------------------------------------------------------------------------
def build_violations(df: pd.DataFrame) -> pd.DataFrame:
    """One row per violation. Rows without a violation code (clean inspections) are excluded."""
    cols = INSPECTION_KEY + ["violation_code", "violation_description", "critical_flag",
                             "boro", "zipcode", "cuisine_description", "nta"]
    v = df.loc[df["violation_code"].notna(), cols].copy()
    v["is_critical"] = v["critical_flag"].eq("Critical")
    _add_time_parts(v)
    return v.reset_index(drop=True)


def build_inspections(df: pd.DataFrame) -> pd.DataFrame:
    """One row per inspection visit, with violation counts rolled up."""
    first = df.groupby(INSPECTION_KEY, as_index=False).agg(
        dba=("dba", "first"),
        boro=("boro", "first"),
        zipcode=("zipcode", "first"),
        nta=("nta", "first"),
        tract_geoid=("tract_geoid", "first"),
        cuisine_description=("cuisine_description", "first"),
        inspection_program=("inspection_program", "first"),
        inspection_visit=("inspection_visit", "first"),
        action=("action", "first"),
        score=("score", "first"),
        grade=("grade", "first"),
        grade_date=("grade_date", "first"),
        n_violations=("violation_code", "count"),  # count ignores nulls -> clean inspections = 0
        n_critical=("critical_flag", lambda s: (s == "Critical").sum()),
    )
    i = first
    i["n_not_critical"] = i["n_violations"] - i["n_critical"]

    i["is_initial_cycle"] = i["inspection_type"].eq(INITIAL_CYCLE)
    i["is_reinspection_cycle"] = i["inspection_type"].eq(RE_INSPECTION_CYCLE)

    # Grade implied by the score. Needed because initial inspections scoring 14+ are left ungraded
    # (the restaurant gets a chance to improve before a B/C is issued on re-inspection).
    i["score_band_grade"] = pd.cut(i["score"], [-1, GRADE_A_MAX, GRADE_B_MAX, np.inf],
                                   labels=["A", "B", "C"]).astype("string")
    i["is_A_score"] = i["score"] <= GRADE_A_MAX  # NaN scores -> False; filter to scored rows first

    # DOHMH closure (includes re-closures)
    i["is_closure"] = i["action"].str.contains("Closed by DOHMH|re-closed by DOHMH", case=False, na=False)

    _add_time_parts(i)
    return i.sort_values(["camis", "inspection_date"]).reset_index(drop=True)


def build_restaurants(df: pd.DataFrame, inspections: pd.DataFrame) -> pd.DataFrame:
    """One row per restaurant: descriptive attributes, features, and modeling targets."""
    # Attributes from each restaurant's most recent record
    latest = (df.sort_values("inspection_date")
                .groupby("camis").tail(1)
                .set_index("camis")[["dba", "boro", "zipcode", "cuisine_description", "nta",
                                     "community_board", "council_district", "tract_geoid",
                                     "latitude", "longitude",
                                     "first_inspection_full", "had_prepermit"]])  # full-history facts

    # Chain vs independent: normalize names so "DUNKIN" and "DUNKIN'" match
    latest["dba_normalized"] = (latest["dba"].str.upper()
                                .str.replace(r"[^A-Z0-9 ]", "", regex=True)
                                .str.replace(r"\s+", " ", regex=True).str.strip())
    locations = latest["dba_normalized"].map(latest["dba_normalized"].value_counts())
    latest["n_locations"] = locations
    latest["is_chain"] = locations >= CHAIN_MIN_LOCATIONS

    # Inspection history within the analysis window (all inspection types)
    hist = inspections.groupby("camis").agg(
        first_inspection=("inspection_date", "min"),
        last_inspection=("inspection_date", "max"),
        n_inspections=("inspection_date", "size"),
        n_closures=("is_closure", "sum"),
    )

    # ---- PRIMARY TARGET: average score on initial cycle inspections ----
    ic = inspections[inspections["is_initial_cycle"] & inspections["score"].notna()]
    initial = ic.groupby("camis").agg(
        n_initial_inspections=("score", "size"),
        avg_initial_score=("score", "mean"),            # <- primary target (lower = better)
        pct_initial_A=("is_A_score", "mean"),           # share of initial inspections scoring <= 13
        avg_initial_violations=("n_violations", "mean"),
        avg_initial_critical=("n_critical", "mean"),
    )

    # ---- SECONDARY TARGET: share of graded inspections that received an A ----
    graded = inspections[inspections["grade"].isin(["A", "B", "C"])]
    grades = graded.groupby("camis").agg(
        n_graded_inspections=("grade", "size"),
        pct_graded_A=("grade", lambda s: (s == "A").mean()),
    )

    r = latest.join(hist).join(initial).join(grades)
    r["closures_per_inspection"] = r["n_closures"] / r["n_inspections"]
    return r.reset_index()


def _add_time_parts(frame: pd.DataFrame) -> None:
    d = frame["inspection_date"]
    frame["year"] = d.dt.year
    frame["month"] = d.dt.month
    frame["year_month"] = d.dt.to_period("M").dt.to_timestamp()
    frame["season"] = frame["month"].map(SEASONS)


# --------------------------------------------------------------------------------------------
# Step 3: build, save, load
# --------------------------------------------------------------------------------------------
def build_all(save: bool = True, verbose: bool = True):
    """Run the full pipeline from the raw CSV. Saves parquet files to data/processed/."""
    df, _ = clean_raw(load_raw(), verbose=verbose)
    violations = build_violations(df)
    inspections = build_inspections(df)
    restaurants = build_restaurants(df, inspections)
    if save:
        PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
        violations.to_parquet(PROCESSED_DIR / "violations.parquet", index=False)
        inspections.to_parquet(PROCESSED_DIR / "inspections.parquet", index=False)
        restaurants.to_parquet(PROCESSED_DIR / "restaurants.parquet", index=False)
    if verbose:
        print(f"\nviolations:  {len(violations):>8,} rows\ninspections: {len(inspections):>8,} rows"
              f"\nrestaurants: {len(restaurants):>8,} rows")
    return violations, inspections, restaurants


def load_tables(rebuild: bool = False):
    """Load the three cleaned tables, building them from the raw CSV first if needed."""
    files = [PROCESSED_DIR / f"{n}.parquet" for n in ("violations", "inspections", "restaurants")]
    if rebuild or not all(f.exists() for f in files):
        return build_all(save=True)
    tables = tuple(pd.read_parquet(f) for f in files)
    # Cached files built before the analysis window existed (or with a different window) are stale
    if tables[1]["inspection_date"].min() < ANALYSIS_START or "first_inspection_full" not in tables[2]:
        print("Cached tables predate the current analysis window -> rebuilding (~35s)...")
        return build_all(save=True)
    return tables


if __name__ == "__main__":
    build_all()
