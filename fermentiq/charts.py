"""The four report charts, drawn in any Theme from style.py.

Each plot function writes a PNG to `out` (a file path or an in-memory buffer).
In a report they stand side by side, each under its title and note from report.chart_texts.
"""

import io
import logging
import threading
from functools import wraps

import matplotlib
matplotlib.use("Agg")  # draw to files, no window
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager

from .kinetics import logistic
from .report import chart_texts, number, pellet_correlation, ph_comparison
from .style import FONTS, get_theme, rc_params

logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
for _font in sorted(FONTS.glob("*.ttf")):
    font_manager.fontManager.addfont(_font)

# matplotlib styling is process-wide; the upload app serves several visitors at once,
# so charts are drawn one at a time to keep each visitor's theme intact.
_DRAW_LOCK = threading.Lock()


def _draw(plot):
    """Run a plot function under the theme's matplotlib settings."""
    @wraps(plot)
    def wrapper(kin, out, theme=None, in_report=False):
        t = get_theme(theme)
        with _DRAW_LOCK, plt.rc_context(rc_params(t, in_report)):
            fig = plot(kin, t, in_report)
            fig.savefig(out, format="png")
            plt.close(fig)
    return wrapper


def render_png(plot_fn, kin, theme=None, in_report=False):
    """A chart as PNG bytes (nothing written to disk)."""
    buffer = io.BytesIO()
    plot_fn(kin, buffer, theme, in_report)
    return buffer.getvalue()


def _new_chart(t, title, note, in_report):
    fig, ax = plt.subplots()
    if not in_report:  # it gives the title and a note above the chart as text
        ax.set_title(title)
        ax.text(0, 1.03, note, transform=ax.transAxes, fontsize=8.5, color=t.ink_secondary, va="bottom")
    return fig, ax


def _legend(ax, place, in_report):
    """In a free corner of a large chart, or in one line above a small one."""
    if not in_report:
        ax.legend(loc=place)
        return
    marks, names = ax.get_legend_handles_labels()
    ax.figure.legend(marks, [name.removesuffix(EXCLUDED) for name in names], loc="outside upper left",
                     ncols=len(names), borderpad=0.2, borderaxespad=0, handlelength=1.42, handletextpad=0.4,
                     columnspacing=1)  # the handle is as long as two dashes of the logistic fit


def _end_label(ax, t, x, y, text):
    """Label a line at its last point instead of relying on color alone."""
    ax.annotate(text, (x, y), xytext=(6, 0), textcoords="offset points",
                va="center", fontsize=8.5, color=t.ink_secondary)


def _name_samples(ax, t, samples, x, y):
    """Each sample's number beside its dot, in the first place where it covers no other dot and no other number."""
    ax.figure.draw_without_rendering()  # from now on, places on the axes are places on the picture
    dots = ax.transData.transform(np.column_stack([x, y])) * 72 / ax.figure.dpi  # in points
    taken = [(left - 4, low - 4, left + 4, low + 4) for left, low in dots]
    for sample, value_x, value_y, (left, low) in zip(samples, x, y, dots):
        width = 5 * len(f"S{sample}")
        places = [(left + dx, low + dy, left + dx + width, low + dy + 8) for dx, dy in (
            (6, 3), (6, -11), (-width / 2, 6), (-width / 2, -14), (-6 - width, 3), (-6 - width, -11))]
        covered = [sum(a < g and e < c and b < h and f < d for e, f, g, h in taken) for a, b, c, d in places]
        place = places[covered.index(min(covered))]
        taken.append(place)
        ax.annotate(f"S{sample}", (value_x, value_y), textcoords="offset points",
                    xytext=(place[0] - left, place[1] - low), fontsize=8, color=t.ink_secondary)


def _from_zero(ax, highest):
    """Start the axis at 0 and leave room above the highest dot, also when all values are close together."""
    ax.set_ylim(0, max(ax.get_ylim()[1], highest * 1.05))


EXCLUDED = " (excluded from fit)"


def _usable(kin):
    return kin["table"][kin["table"]["left_out"] == ""]


def _plot_od_points(ax, t, kin, column):
    df = _usable(kin)
    ok, flagged = df[df["od_flag"] == ""], df[df["od_flag"] != ""]
    if len(ok):
        ax.plot(ok["t_h"], ok[column], t.markers[0], color=t.series[0], label="OD600")
    if len(flagged):
        ax.plot(flagged["t_h"], flagged[column], t.markers[0], mfc=t.surface, mec=t.series[0],
                label="Near instrument limit" + EXCLUDED * bool(kin["logistic"]))
    if not df["t_h"].max():  # the only sample is the first: show an hour, not a time below zero
        ax.set_xlim(-0.05, 1)


@_draw
def plot_growth(kin, t, in_report=False):
    """OD600 over time with the logistic fit."""
    fit = kin["logistic"]
    fig, ax = _new_chart(t, "Growth curve", "OD600 over time" + (
        f" with logistic fit · max OD (K) = {fit['K_od']:.2f}, R² = {fit['r2']:.3f}" if fit else ""), in_report)
    if fit:
        time = np.linspace(0, _usable(kin)["t_h"].max(), 200)
        ax.plot(time, logistic(time, fit["K_od"], fit["od0"], fit["r_per_h"]), color=t.muted, lw=1.5,
                ls=(0, (3, 2)), label="Logistic fit", zorder=1)
    _plot_od_points(ax, t, kin, "od600")
    ax.set(xlabel="Time (h)", ylabel="OD600")
    _from_zero(ax, _usable(kin)["od600"].max())
    _legend(ax, "lower right", in_report)
    return fig


@_draw
def plot_ln_od(kin, t, in_report=False):
    """ln(OD600) with the μmax regression window."""
    mu = kin["mu_max"]
    fig, ax = _new_chart(t, "Specific growth rate", "ln(OD600) over time · " + (
        f"slope of the steepest linear stretch = μmax ({mu['mu_max_per_h']:.2f} h⁻¹, R² = {mu['r2']:.3f})" if mu else
        "no stretch steep and straight enough for a growth rate"), in_report)
    _plot_od_points(ax, t, kin, "ln_od")
    if mu:
        t_line = np.array([mu["t_start_h"], mu["t_end_h"]])
        ax.plot(t_line, mu["ln_od0"] + mu["mu_max_per_h"] * t_line, color=t.series[1], ls=t.linestyles[1], zorder=1,
                label=f"μmax fit (samples {mu['first_sample']}–{mu['last_sample']})")
    ax.set(xlabel="Time (h)", ylabel="ln(OD600)")
    low, high = ax.get_ylim()
    spare = max(0, 1 - (high - low)) / 2  # show at least one unit, or noise in a flat culture looks like jumps
    ax.set_ylim(low - spare, high + spare)
    _legend(ax, "lower right", in_report)
    return fig


@_draw
def plot_ph(kin, t, in_report=False):
    """Bioreactor probe vs bench meter pH."""
    df, mu = kin["table"].dropna(subset=["t_h"]), kin["mu_max"]
    fig, ax = _new_chart(t, "pH during the run", ph_comparison(kin["table"]), in_report)
    for i, (column, label, short) in enumerate([("ph_probe", "Bioreactor probe", "Probe"),
                                                ("ph_meter", "Bench pH meter", "Meter")]):
        rows = df.dropna(subset=[column])  # the line goes on past a sample whose reading is missing
        if len(rows):
            ax.plot(rows["t_h"], rows[column], marker=t.markers[i], ls=t.linestyles[i], color=t.series[i], label=label)
            _end_label(ax, t, rows["t_h"].iloc[-1], rows[column].iloc[-1], short)
    end = df["t_h"].max() or 1
    if mu:
        side, gap = ("left", 5) if mu["t_end_h"] < end / 2 else ("right", -5)  # where the chart has room
        ax.axvline(mu["t_end_h"], color=t.baseline, lw=1, zorder=0)
        ax.annotate("End of exponential growth", (mu["t_end_h"], df[["ph_probe", "ph_meter"]].max(axis=None)),
                    xytext=(gap, 0), textcoords="offset points", fontsize=8, color=t.ink_secondary, va="top", ha=side)
    ax.set(xlabel="Time (h)", ylabel="pH")
    ax.set_xlim(right=end * 1.1)
    _legend(ax, "lower left", in_report)
    return fig


@_draw
def plot_pellet(kin, t, in_report=False):
    """Recomputed wet pellet weight against OD600."""
    df = kin["table"].dropna(subset=["ln_od", "pellet_recomputed_g"])
    volume, r = kin["settings"].pellet_volume_ml, pellet_correlation(kin)
    fig, ax = _new_chart(t, "Pellet weight vs OD600",
                         f"Wet pellet from {volume:g} mL culture, recomputed from tube weights"
                         + ("" if np.isnan(r) else f" · correlation r = {number(r, 2)}"), in_report)
    mg = df["pellet_recomputed_g"] * 1000
    ax.plot(df["od600"], mg, t.markers[0], color=t.series[0], label="Sample")
    ax.set(xlabel="OD600", ylabel="Wet pellet (mg)")
    _from_zero(ax, mg.max())
    if in_report:  # as high as the chart beside it
        _legend(ax, None, in_report)
    _name_samples(ax, t, df["sample"], df["od600"], mg)
    return fig


ALL_CHARTS = {  # file name -> plot function, in report order
    "growth_curve": plot_growth,
    "specific_growth_rate": plot_ln_od,
    "ph": plot_ph,
    "pellet_vs_od": plot_pellet,
}
NO_CHART = {  # what is said in place of a chart the record has no numbers for
    "growth_curve": "No growth chart: no sample has both a time and an OD600 reading.",
    "specific_growth_rate": "No growth chart: no sample has both a time and an OD600 reading.",
    "ph": "No pH chart: no sample has both a time and a pH reading.",
    "pellet_vs_od": "No pellet chart: no sample has both an OD600 reading and a pellet weight that can be worked out.",
}


def charts_for(kin):
    """The charts this record has numbers for: file name -> plot function."""
    df = kin["table"]
    growth, ph = df["left_out"] == "", df["t_h"].notna() & df[["ph_probe", "ph_meter"]].notna().any(axis=1)
    pellet = df[["ln_od", "pellet_recomputed_g"]].notna().all(axis=1)
    rows = {"growth_curve": growth, "specific_growth_rate": growth, "ph": ph, "pellet_vs_od": pellet}
    return {name: plot for name, plot in ALL_CHARTS.items() if rows[name].any()}


def chart_panels(kin):
    """What a report shows for each chart: (title, note, description, plot function).

    Without numbers for a chart there is no plot function, and the note says why. Both growth charts need the same
    numbers, so that is said once.
    """
    drawn = charts_for(kin)
    return [(title, note if name in drawn else NO_CHART[name], description, drawn.get(name))
            for name, (title, note, description) in chart_texts(kin).items()
            if name in drawn or name != "specific_growth_rate"]
