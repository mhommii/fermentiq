"""The on-screen charts: the same four as charts.py, drawn by the browser so a reader can point at a sample.

They always use the app's own dark colors. The look picked for downloads only changes charts.py.
Only numbers and sample numbers go in, never text from the PDF.
"""

import altair as alt
import numpy as np
import pandas as pd

from .kinetics import logistic
from .style import THEMES

T = THEMES["modern"]
OD_COLOR, FIT_COLOR = T.series[0], T.series[1]
HEIGHT = 300
USED, LEFT_OUT = "Used in the fit", "Left out of the fit"


def _points(kin):
    df = kin["table"]
    return pd.DataFrame({
        "sample": "S" + df["sample"].astype(str), "t_h": df["t_h"], "od": df["od600"], "ln_od": df["ln_od"],
        "probe": df["ph_probe"], "meter": df["ph_meter"], "pellet": df["pellet_recomputed_g"] * 1000,
        "used": np.where(df["od_flag"] == "", USED, LEFT_OUT),
    })


def _x(data, title="Time (h)"):
    return alt.X("t_h:Q", title=title, scale=alt.Scale(domain=[0, float(data["t_h"].max()) * 1.04], nice=False),
                 axis=alt.Axis(grid=False, tickCount=7, format="~g", labelFlush=False))


def _tip(*fields):
    """What a reader sees when pointing at a sample. fields: (column, name, number format or None)."""
    return [alt.Tooltip(f, title=t, format=fmt) if fmt else alt.Tooltip(f, title=t) for f, t, fmt in fields]


def _finish(chart):
    return (chart.properties(height=HEIGHT, background="transparent")
            .configure(font="FiraSans, sans-serif")
            .configure_view(stroke=None)
            .configure_axis(gridColor=T.grid, domainColor=T.baseline, tickColor=T.baseline, labelColor=T.ink_secondary,
                            titleColor=T.ink_secondary, labelFontSize=12, titleFontSize=13, titleFontWeight="normal",
                            gridOpacity=1)
            .configure_legend(orient="top", title=None, labelColor=T.ink_secondary, labelFontSize=13, symbolSize=90,
                              padding=0, offset=8, labelLimit=320))


def _od_points(data, field, title):
    """Sample dots (hollow where the reading was left out of the fit), with a hit area larger than the dot."""
    y = alt.Y(f"{field}:Q", title=title, axis=alt.Axis(tickCount=6, format="~g"))
    domain, fill, stroke = [USED, LEFT_OUT], [OD_COLOR, T.page], [T.page, OD_COLOR]
    if (data["used"] == USED).all():
        domain, fill, stroke = domain[:1], fill[:1], stroke[:1]
    base = alt.Chart(data).encode(x=_x(data), y=y)
    dots = base.mark_point(size=110, filled=True, opacity=1, strokeWidth=2).encode(
        fill=alt.Fill("used:N", scale=alt.Scale(domain=domain, range=fill), legend=alt.Legend(symbolStrokeWidth=2)),
        stroke=alt.Stroke("used:N", scale=alt.Scale(domain=domain, range=stroke)))
    hit = base.mark_point(size=900, opacity=0, filled=True).encode(tooltip=_tip(
        ("sample", "Sample", None), ("t_h", "Time (h)", ".2f"), ("od", "OD600", ".3f"),
        ("ln_od", "ln(OD600)", ".2f"), ("used", "Fit", None)))
    return dots, hit


def _window(kin):
    """Shaded stretch the maximum growth rate was measured over."""
    mu = kin["mu_max"]
    band = pd.DataFrame({"a": [mu["t_start_h"]], "b": [mu["t_end_h"]],
                         "text": [f"μmax, S{mu['first_sample']}–S{mu['last_sample']}"]})
    rect = alt.Chart(band).mark_rect(color=FIT_COLOR, opacity=0.13).encode(x="a:Q", x2="b:Q")
    label = alt.Chart(band).mark_text(align="left", baseline="top", dx=6, dy=6, color=T.ink_secondary,
                                      fontSize=12).encode(x="a:Q", y=alt.value(0), text="text:N")
    return rect, label


def growth(kin):
    """OD600 over time with the logistic fit."""
    data, fit = _points(kin), kin["logistic"]
    t = np.linspace(0, data["t_h"].max(), 120)
    curve = alt.Chart(pd.DataFrame({"t_h": t, "od": logistic(t, fit["K_od"], fit["od0"], fit["r_per_h"])})).mark_line(
        color=T.ink_secondary, strokeWidth=2, opacity=0.65).encode(x=_x(data), y="od:Q")
    rect, label = _window(kin)
    dots, hit = _od_points(data, "od", "OD600")
    return _finish(alt.layer(rect, curve, dots, label, hit))


def ln_od(kin):
    """ln(OD600) over time with the straight stretch whose slope is the maximum growth rate."""
    data, mu = _points(kin), kin["mu_max"]
    window = data[(data["t_h"] >= mu["t_start_h"]) & (data["t_h"] <= mu["t_end_h"])]
    start = window["ln_od"].mean() - mu["mu_max_per_h"] * window["t_h"].mean()
    ends = np.array([mu["t_start_h"], mu["t_end_h"]])
    line = alt.Chart(pd.DataFrame({"t_h": ends, "ln_od": start + mu["mu_max_per_h"] * ends})).mark_line(
        color=FIT_COLOR, strokeWidth=3).encode(x=_x(data), y="ln_od:Q")
    rect, label = _window(kin)
    dots, hit = _od_points(data, "ln_od", "ln(OD600)")
    return _finish(alt.layer(rect, line, dots, label, hit))


def ph(kin):
    """pH over time from the bioreactor probe and the bench meter; pointing anywhere shows the nearest sample."""
    data = _points(kin)
    names = {"probe": "Bioreactor probe", "meter": "Bench meter"}
    long = data.melt(id_vars=["sample", "t_h"], value_vars=["probe", "meter"], var_name="which",
                     value_name="ph").dropna(subset=["ph"])
    long["which"] = long["which"].map(names)
    y = alt.Y("ph:Q", title="pH", scale=alt.Scale(zero=False, nice=True), axis=alt.Axis(tickCount=6, format=".1f"))
    color = alt.Color("which:N", scale=alt.Scale(domain=list(names.values()), range=[T.series[0], T.series[1]]))
    lines = alt.Chart(long).encode(x=_x(data), y=y, color=color)
    near = alt.selection_point(nearest=True, on="pointerover", fields=["t_h"], empty=False, clear="pointerout")
    hover = alt.Chart(data).encode(x=_x(data), tooltip=_tip(
        ("sample", "Sample", None), ("t_h", "Time (h)", ".2f"), ("probe", names["probe"], ".2f"),
        ("meter", names["meter"], ".2f")))
    rule = hover.mark_rule(color=T.ink_secondary, strokeWidth=1).encode(
        opacity=alt.condition(near, alt.value(0.7), alt.value(0)))
    catch = hover.mark_bar(size=46, opacity=0).add_params(near)
    dots = lines.mark_point(size=80, filled=True, opacity=1, stroke=T.page, strokeWidth=2)
    return _finish(alt.layer(rule, lines.mark_line(strokeWidth=2), dots, catch))


def _name_sides(data, x, y, across=0.075, up=0.09):
    """Where each sample's name goes: right of its dot, or left when a neighbour's dot or name is in the way."""
    px, py = data[x] / data[x].max(), data[y] / data[y].max()
    side = []
    for i in data.index:
        near = (py - py[i]).abs() < up
        side.append("left" if (near & (px > px[i]) & (px - px[i] < across)).any() else "right")
    return side


def pellet(kin):
    """Wet pellet weight against OD600, for the samples whose weight can be worked out."""
    data = _points(kin).dropna(subset=["pellet"])
    data["side"] = _name_sides(data, "od", "pellet")
    base = alt.Chart(data).encode(
        x=alt.X("od:Q", title="OD600", scale=alt.Scale(domain=[0, float(data["od"].max()) * 1.08], nice=False),
                axis=alt.Axis(grid=False, tickCount=7, format="~g", labelFlush=False)),
        y=alt.Y("pellet:Q", title="Wet pellet (mg)", scale=alt.Scale(domainMin=0), axis=alt.Axis(tickCount=6)))
    dots = base.mark_point(size=110, filled=True, opacity=1, color=T.series[0], stroke=T.page, strokeWidth=2)
    names = [base.transform_filter(alt.datum.side == side).mark_text(
        dx=dx, align=align, color=T.ink_secondary, fontSize=12).encode(text="sample:N")
        for side, dx, align in (("right", 11, "left"), ("left", -11, "right"))]
    hit = base.mark_point(size=900, filled=True, opacity=0).encode(tooltip=_tip(
        ("sample", "Sample", None), ("od", "OD600", ".3f"), ("pellet", "Wet pellet (mg)", ".1f")))
    return _finish(alt.layer(dots, *names, hit))
