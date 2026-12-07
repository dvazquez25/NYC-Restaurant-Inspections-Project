# NYC-Restaurant-Inspections-Project
Analyzing the New York City restaurant dining landscape and public health compliance using the Department of Health and Mental Hygiene (DOHMH) Restaurant Inspection dataset to evaluate food safety standards, violation patterns, spatial and temporal trends, and inspection outcome drivers.

DSBA/MBAD 6211 group project · Presentation: Dec 9, 2026

## Getting started (first time)

1. **Clone the repo** and open a terminal in the project folder:
   ```
   git clone https://github.com/dvazquez25/NYC-Restaurant-Inspections-Project.git
   cd NYC-Restaurant-Inspections-Project
   ```
2. **Create a Python environment and install packages** (Python 3.11+):
   ```
   python3 -m venv .venv
   source .venv/bin/activate          # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```
3. **Add the raw data file.** It is too big for GitHub (160 MB), so get
   `nyc_rest_inspection_08_31_26.csv` from the team's shared Google Drive and put it in `data/raw/`.
   Use this exact file, not a fresh download from NYC Open Data: the live dataset changes daily and
   our numbers must match.
4. **Open a notebook** in VS Code or Jupyter and select the `.venv` Python kernel. The first notebook run
   builds the cleaned tables automatically (~1 minute, then cached in `data/processed/`).

## Loading data in your own notebook

```python
import sys; sys.path.insert(0, "..")      # notebooks live in notebooks/, code in src/

from src.cleaning import load_tables
violations, inspections, restaurants = load_tables()

from src.census import load_restaurants_census, area_summary
rc = load_restaurants_census()                      # restaurants + Census demographics
zips = area_summary("zip", min_restaurants=30)      # one row per zip, ready to plot
zips_map = area_summary("zip", min_restaurants=30, with_geometry=True)   # ...ready to map

from src.plot_style import apply_style
apply_style()                                       # shared chart style for the deck
```

Every column is explained in **[`docs/data_dictionary.md`](docs/data_dictionary.md)**.
No Census API key is needed; the Census data is already in `data/external/`.

## Project structure

| Path | What's there |
|---|---|
| `src/cleaning.py` | Raw CSV -> cleaned `violations`, `inspections`, `restaurants` tables |
| `src/census.py` | Census ACS merge, `area_summary()`, map shapes |
| `src/plot_style.py` | Shared colors and chart style |
| `notebooks/01_cleaning.ipynb` | Cleaning decisions, explained and validated |
| `notebooks/02_aggregate_metrics.ipynb` | Critical violation rate, violations per cycle, monthly closure rate |
| `notebooks/03_compliance_analytics.ipynb` | Grade outcomes by borough, cuisine, zip and time |
| `notebooks/04_text_mining.ipynb` | Violation text mining / topics |
| `notebooks/05_time_series.ipynb` | Trends, seasonality, geographic differences, forecasting |
| `notebooks/06_census_integration.ipynb` | Census integration + key demographic findings |
| `notebooks/07_census_eda.ipynb` | Census visual analytics: maps, neighborhoods, demographics |
| `notebooks/08_drivers_model.ipynb` | Drivers model: linear, logistic, random forest, gradient boosting |
| `data/external/` | Census ACS tables, NTA names, NYC map shapes (committed) |
| `data/raw/`, `data/processed/` | Raw CSV and cached tables (**not** committed) |
| `outputs/figures/` | Saved charts for the report and slides |
| `docs/data_dictionary.md` | Column definitions and sources |

## Team git workflow

1. **`git pull` before you start working** every time.
2. **Only edit your own notebook(s).** Notebooks merge badly, so never save over a teammate's notebook.
   Want to build on someone's work? Make a copy with your own name.
3. Shared code goes in `src/`. Tell the group before changing a function others use.
4. **Never commit data files** from `data/raw/` or `data/processed/` (`.gitignore` blocks them; check `git status`).
5. When you finish a chunk: `git add -A`, `git commit -m "what you did"`, `git push`.
