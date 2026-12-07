"""
Shared chart style so every team member's figures look like one deck.

    from src.plot_style import apply_style, COLORS, SERIES, SEQUENTIAL, DIVERGING
    apply_style()

Rules of thumb (keep the final presentation consistent):
  * One series            -> COLORS["blue"]
  * Several categories    -> SERIES in this fixed order (never re-order or cycle; max ~6, fold the rest into "Other")
  * Magnitude on a map    -> SEQUENTIAL colormap (light = low, dark = high)
  * Better/worse vs a midpoint (e.g. cuisine_adj_score, where 0 = typical) -> DIVERGING, centered at 0
  * Context / "everything else" -> COLORS["context"] (gray)
  * Save figures to outputs/figures/ with the notebook number as prefix, e.g. "07_zip_income_map.png", dpi=200
"""

import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

COLORS = {
    "blue": "#2a78d6",
    "orange": "#eb6834",
    "ink": "#0b0b0b",       # titles / primary text
    "muted": "#52514e",     # axis labels, annotations
    "grid": "#e4e3df",
    "context": "#b5b4ae",   # de-emphasized bars/points
    "surface": "#fcfcfb",   # background
}

# Categorical palette, fixed order (blue, orange, aqua, yellow, magenta, green, violet, red)
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]

# Consistent borough colors across everyone's charts
BORO_COLORS = dict(zip(["Manhattan", "Brooklyn", "Queens", "Bronx", "Staten Island"], SERIES))

# Single-hue light -> dark blue, for magnitudes (income, avg score, density...)
SEQUENTIAL = LinearSegmentedColormap.from_list("seq_blue", ["#eaf2fc", "#9cc3ef", "#2a78d6", "#0e3d7a"])

# Blue (better / below 0) -> neutral gray -> orange (worse / above 0). Use with a centered norm:
#   from matplotlib.colors import TwoSlopeNorm; norm = TwoSlopeNorm(vcenter=0)
DIVERGING = LinearSegmentedColormap.from_list("div_blue_orange", ["#1f5fae", "#9cc3ef", "#e4e3df", "#f4b393", "#c4501f"])


def apply_style() -> None:
    plt.rcParams.update({
        "figure.facecolor": COLORS["surface"], "axes.facecolor": COLORS["surface"],
        "savefig.facecolor": COLORS["surface"],
        "axes.edgecolor": COLORS["grid"], "axes.labelcolor": COLORS["muted"],
        "xtick.color": COLORS["muted"], "ytick.color": COLORS["muted"], "text.color": COLORS["ink"],
        "axes.grid": True, "grid.color": COLORS["grid"], "grid.linewidth": 0.8, "axes.axisbelow": True,
        "axes.spines.top": False, "axes.spines.right": False,
        "font.size": 10, "axes.titlesize": 12, "axes.titleweight": "bold", "axes.titlelocation": "left",
        "legend.frameon": False, "axes.prop_cycle": plt.cycler(color=SERIES),
        "lines.linewidth": 2, "figure.dpi": 110,
    })


def map_axes(ax) -> None:
    """Strip axes/grid for choropleth maps."""
    ax.set_axis_off()
    ax.set_aspect("equal")
