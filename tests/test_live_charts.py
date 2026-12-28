"""The on-screen charts must draw exactly the numbers in the computed tables."""

from pathlib import Path

import numpy as np
import pytest

from edited_record import FIELDS, edited_record
from fermentiq import live_charts
from fermentiq.kinetics import analyze, logistic
from fermentiq.parse_record import parse_record

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "sample_batch_record.pdf"


@pytest.fixture(scope="module")
def kin():
    return analyze(parse_record(SAMPLE))


def drawn(chart, *fields):
    """The rows behind the part of the chart that has these fields."""
    return next(data for data in chart.to_dict()["datasets"].values() if set(fields) <= set(data[0]))


def line(chart, *fields):
    """The rows behind a line, which has these fields only (no sample names)."""
    return next(data for data in chart.to_dict()["datasets"].values() if set(fields) == set(data[0]))


def column(data, field):
    return [row[field] for row in data]


@pytest.mark.parametrize("name, field, source", [("growth", "od", "od600"), ("ln_od", "ln_od", "ln_od")])
def test_dots_are_the_samples(kin, name, field, source):
    table = kin["table"]
    dots = drawn(getattr(live_charts, name)(kin), "sample", field)
    assert column(dots, "sample") == [f"S{s}" for s in table["sample"]]
    assert np.allclose(column(dots, "t_h"), table["t_h"]) and np.allclose(column(dots, field), table[source])
    left_out = [int(row["sample"][1:]) for row in dots if row["kind"] == "Left out of the fit"]
    assert left_out == kin["logistic"]["excluded_samples"]


def test_curve_is_the_logistic_fit(kin):
    fit = kin["logistic"]
    curve = line(live_charts.growth(kin), "t_h", "od")
    hours = np.array(column(curve, "t_h"))
    assert np.allclose(column(curve, "od"), logistic(hours, fit["K_od"], fit["od0"], fit["r_per_h"]))


def test_slope_of_the_line_is_the_growth_rate(kin):
    mu = kin["mu_max"]
    a, b = line(live_charts.ln_od(kin), "t_h", "ln_od")
    assert (a["t_h"], b["t_h"]) == (mu["t_start_h"], mu["t_end_h"])
    window = kin["table"].iloc[:3]  # and it runs through its samples
    assert np.isclose(np.interp(window["t_h"].mean(), [a["t_h"], b["t_h"]], [a["ln_od"], b["ln_od"]]), window["ln_od"].mean())
    assert np.isclose((b["ln_od"] - a["ln_od"]) / (b["t_h"] - a["t_h"]), mu["mu_max_per_h"])


def test_ph_and_pellet_values(kin):
    table = kin["table"]
    ph = drawn(live_charts.ph(kin), "which", "ph")
    for name, source in (("Bioreactor probe", "ph_probe"), ("Bench meter", "ph_meter")):
        assert [row["ph"] for row in ph if row["which"] == name] == list(table[source])
    weighed = table.dropna(subset=["pellet_recomputed_g"])
    pellets = drawn(live_charts.pellet(kin), "sample", "pellet")
    assert column(pellets, "sample") == [f"S{s}" for s in weighed["sample"]]  # sample 2 has no possible weight
    assert np.allclose(column(pellets, "pellet"), weighed["pellet_recomputed_g"] * 1000)


def pop_ups(chart):
    """What a reader sees when pointing at a sample: the name of each value -> its column."""
    return [{tip["title"]: tip["field"] for tip in layer["encoding"]["tooltip"]}
            for layer in chart.to_dict()["layer"] if "tooltip" in layer["encoding"]]


@pytest.mark.parametrize("name", ["growth", "ln_od", "ph", "pellet"])
def test_a_pop_up_never_shows_the_name_of_a_column(kin, name):
    chart = getattr(live_charts, name)(kin)
    assert pop_ups(chart) and all("Sample" in tips for tips in pop_ups(chart))
    assert chart.to_dict()["config"]["mark"] == {"tooltip": None}  # Streamlit would add one to every other mark


def test_a_missing_ph_is_a_dash_in_the_pop_up():
    chart = live_charts.ph(analyze(edited_record(("process", 4, "ph_meter", ""), ("process", 5, "*", ""))))
    tips = pop_ups(chart)[0]
    rows = {row["sample"]: (row[tips["Bioreactor probe"]], row[tips["Bench meter"]])
            for row in drawn(chart, "sample", tips["Bench meter"])}
    assert (rows["S3"], rows["S4"], rows["S5"]) == (("6.40", "6.19"), ("5.91", "–"), ("–", "–"))
    assert sorted(row["sample"] for row in drawn(chart, "which", "ph")).count("S4") == 1  # and only one dot is drawn


def test_only_samples_with_a_clear_reading_are_drawn():
    kin = analyze(edited_record(("od", 2, "a_raw_1", ""), ("od", 5, "a_raw_1", "0.000")))
    for name in ("growth", "ln_od", "pellet"):
        assert not {"S2", "S5"} & set(column(drawn(getattr(live_charts, name)(kin), "sample"), "sample"))


@pytest.mark.parametrize("changes, legend, shaded", [
    ([], ["Used in the fit", "Left out of the fit"], True),
    ([("od", 5, "a_raw_1", "0.880"), ("od", 6, "a_raw_1", "0.890")], None, True),  # one kind of dot explains itself
    ([("od", range(4, 13), "*", "")], None, True),
    ([("od", range(3, 13), "*", "")], None, False),
    ([("od", 1, "a_raw_1", "0.950"), ("od", range(3, 13), "*", "")], ["In range", "Near the instrument's limit"], False),
])
def test_the_legend_and_the_shaded_stretch_match_the_results(changes, legend, shaded):
    kin = analyze(edited_record(*changes))
    for chart in (live_charts.growth(kin).to_dict(), live_charts.ln_od(kin).to_dict()):
        fill = next(layer["encoding"]["fill"] for layer in chart["layer"] if "fill" in layer["encoding"])
        assert (fill["scale"]["domain"] if fill["legend"] else None) == legend
        assert any(layer["mark"]["type"] == "rect" for layer in chart["layer"]) == shaded == (kin["mu_max"] is not None)
        dots = dict(zip(fill["scale"]["domain"], fill["scale"]["range"], strict=True))
        assert all((color == live_charts.OD_COLOR) == (kind in ("Used in the fit", "In range"))
                   for kind, color in dots.items())  # the others are hollow


def test_labels_of_a_short_run():
    kin = analyze(edited_record(*((table, range(2, 13), "*", "") for table in FIELDS)))
    pellet = live_charts.pellet(kin).to_dict()
    assert sum(layer["mark"]["type"] == "text" for layer in pellet["layer"]) == 1  # no layer without a sample
    axis = next(layer["encoding"]["y"]["axis"] for layer in live_charts.ph(kin).to_dict()["layer"]
                if "y" in layer["encoding"])
    assert (axis["format"], axis["tickMinStep"]) == (".1f", 0.1)  # closer ticks would have the same label twice
