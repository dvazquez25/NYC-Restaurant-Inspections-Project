# Data Dictionary

How to load everything (from a notebook inside `notebooks/`):

```python
import sys; sys.path.insert(0, "..")
from src.cleaning import load_tables
from src.census import load_restaurants_census, area_summary, load_map_shapes

violations, inspections, restaurants = load_tables()   # cleaned inspection data (Phase 1)
rc = load_restaurants_census()                          # one row per restaurant + Census demographics
zips = area_summary("zip", min_restaurants=30)          # one row per zip code, ready to plot
```

**Score direction:** NYC inspection scores are penalty points, so **lower = better**. 0-13 = A, 14-27 = B, 28+ = C.

**Time window:** every table covers inspections from **2023-01-01 to 2026-08-25** (`ANALYSIS_START` in
`src/cleaning.py`). Older rows are only the retained history of still-active restaurants (~5% of
inspections), so they are dropped. All metrics and targets are computed within the window. Two restaurant
columns deliberately use the **full** record instead: `had_prepermit` (ever had a pre-permit inspection =
opened recently) and `first_inspection_full` (earliest inspection on record, back to 2007). `first_inspection`
and `last_inspection` are within the window. August 2026 is a partial month, so leave it out of monthly charts.

---

## `area_summary(level, min_restaurants=1, with_geometry=False)` (start here for visual analytics)

One row per area. `level` is `"boro"`, `"zip"`, `"nta"` (neighborhood) or `"tract"`.
`with_geometry=True` returns a GeoDataFrame you can map directly (`boro`, `zip`, `tract` only).
Use `min_restaurants=30` for zip / neighborhood charts: averages over a handful of restaurants are noisy.

### Area ID columns
| Column | Meaning |
|---|---|
| `boro` | Borough name |
| `zipcode` | 5-digit zip code (zip level) |
| `nta`, `nta_name` | Neighborhood Tabulation Area code and name, e.g. `BX01` = Claremont-Bathgate (2010 NTAs) |
| `tract_geoid` | 11-digit 2020 census tract ID (tract level) |

### Inspection metrics (computed from the DOHMH data)
| Column | Meaning |
|---|---|
| `n_restaurants` | Restaurants in the area |
| `n_scored` | Restaurants with at least one initial cycle inspection (= have an `avg_initial_score`) |
| `avg_initial_score` | Mean of restaurants' average initial-inspection scores. **Main performance measure (lower = better)** |
| `median_initial_score` | Median of the same (less sensitive to a few terrible restaurants) |
| `pct_initial_A` | Average share of initial inspections scoring 0-13 (A-level) |
| `pct_graded_A` | Average share of letter-graded inspections that received an A |
| `avg_critical_per_initial` | Average number of **critical** violations per initial inspection |
| `cuisine_adj_score` | Average of (restaurant score minus its cuisine's citywide average). **0 = typical for its cuisines; negative = better than expected; positive = worse.** Use this to compare areas fairly despite different cuisine mixes |
| `pct_chain` | Share of restaurants that are chains (same name at 5+ NYC locations) |
| `closure_rate` | DOHMH closures per inspection |
| `top_cuisine` | Most common cuisine in the area |

### Census demographics (ACS 5-year 2020-2024)
| Column | Meaning |
|---|---|
| `population` | Total residents (not reported at NTA level) |
| `median_age` | Median resident age |
| `median_household_income` | Median household income, $ (Census caps this at $250,001) |
| `median_gross_rent` | Median monthly rent incl. utilities, $ |
| `poverty_rate` | Share of residents below the federal poverty line (0-1) |
| `pct_white_nh`, `pct_black_nh`, `pct_asian_nh` | Share non-Hispanic white / Black / Asian (0-1) |
| `pct_hispanic` | Share Hispanic or Latino, any race (0-1) |
| `pct_foreign_born` | Share born outside the U.S. (0-1) |
| `pct_bachelors_plus` | Share of adults 25+ with a bachelor's degree or higher (0-1) |
| `unemployment_rate` | Unemployed / civilian labor force (0-1) |
| `pop_density` | Residents per square mile of land (tract level only) |

**Where the demographics come from at each level**
* `boro`: Census county estimates (Manhattan = New York County, Brooklyn = Kings, etc.). Exact.
* `zip`: Census ZIP Code Tabulation Areas (ZCTAs), which closely approximate USPS zips. Exact for the ZCTA.
  A few business-only zips (e.g. 10041, 10281 in Lower Manhattan) have no residents, so no demographics/shape.
* `tract`: Census tract estimates (~4,000 residents each). Exact.
* `nta`: **average of the tract values where the area's restaurants are located** (restaurant-weighted).
  An approximation, since neighborhoods aren't published on 2020 tract boundaries.

---

## `rc = load_restaurants_census()` (one row per restaurant)

Everything in the cleaned `restaurants` table (see `notebooks/01_cleaning.ipynb`) plus:
| Column(s) | Meaning |
|---|---|
| `tract2020_geoid` | 2020 census tract the restaurant sits in (spatial join on lat/long) |
| `tract_*` | Demographics of that tract (same measures as above, plus `tract_pop_density`) |
| `tract_income_quintile` | 1 = poorest fifth of NYC tracts ... 5 = richest fifth |
| `zip_*` | Demographics of the restaurant's zip code |
| `boro_*` | Demographics of the restaurant's borough |
| `nta_name` | Neighborhood name |
| `cuisine_adj_score` | Restaurant's `avg_initial_score` minus its cuisine's citywide average |

Key restaurant columns: `camis` (ID), `dba` (name), `cuisine_description`, `is_chain`, `avg_initial_score`,
`pct_initial_A`, `pct_graded_A`, `n_initial_inspections`, `latitude`, `longitude`.

---

## Map shapes: `load_map_shapes(level)`
GeoDataFrames for `"boro"`, `"zip"`, `"tract"` (NYC only, clipped to the shoreline). Stored in
`data/external/geo_nyc/`. Built from Census cartographic boundary files. Usually you'll just use
`area_summary(..., with_geometry=True)`, which already merges them.

## Sources
* NYC DOHMH Restaurant Inspection Results, snapshot dated 2026-08-31 (NYC Open Data `43nn-pn8j`)
* U.S. Census Bureau, American Community Survey 5-year estimates 2020-2024 (tables B01002, B01003, B03002,
  B05002, B15003, B17001, B19013, B23025, B25064), via the Census Data API
* Census TIGER/Line 2024 tracts (spatial join); cartographic boundary files 2024 tracts / 2020 ZCTAs (maps)
* NYC Open Data, *New York City Population By Neighborhood Tabulation Areas* (`swpk-hqdp`), for NTA names
