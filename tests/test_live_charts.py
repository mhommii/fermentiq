"""The on-screen charts must draw exactly the numbers in the computed tables."""

from pathlib import Path

import numpy as np
import pytest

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
    left_out = [int(row["sample"][1:]) for row in dots if row["used"] == live_charts.LEFT_OUT]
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
