"""The charts in the reports: they draw the computed numbers, and nothing that isn't one."""

import re

import matplotlib.pyplot as plt
import numpy as np
import pytest

from edited_record import edited_record, with_od600
from fermentiq.charts import ALL_CHARTS, NO_CHART, chart_panels, charts_for
from fermentiq.kinetics import analyze
from fermentiq.style import CHART_SIZE_IN_REPORT, THEMES, get_theme, rc_params
from test_growth_that_holds_up import CASES, review


@pytest.fixture
def draw():
    """Draw a chart of a record and look at its parts instead of at the picture."""
    def drawn(name, *changes):
        kin = analyze(edited_record(*changes))
        ax = ALL_CHARTS[name].__wrapped__(kin, get_theme(None)).axes[0]
        return ax, kin["table"], {line.get_label(): line.get_xydata() for line in ax.lines}
    yield drawn
    plt.close("all")


def texts(ax):
    return [text.get_text() for text in ax.texts]


def test_only_usable_samples_are_drawn(draw):
    changes = [("od", 2, "a_raw_1", ""), ("od", 4, "a_raw_1", "0.000")]
    for name, column in (("growth_curve", "od600"), ("specific_growth_rate", "ln_od")):
        _, table, lines = draw(name, *changes)
        used = table[table["left_out"] == ""]
        good, flagged = used[used["od_flag"] == ""], used[used["od_flag"] != ""]
        assert np.allclose(lines["OD600"], good[["t_h", column]])
        assert np.allclose(lines["Near instrument limit (excluded from fit)"], flagged[["t_h", column]])
    _, table, lines = draw("pellet_vs_od", *changes)
    assert len(next(iter(lines.values()))) == 7  # not samples 2 and 4, whose OD600 or weight can't be used


def test_the_fitted_curve_follows_the_readings_to_the_end(draw):
    _, table, lines = draw("growth_curve")
    curve, used = lines["Logistic fit"], table[table["od_flag"] == ""]
    assert (curve[0, 0], curve[-1, 0]) == (0, table["t_h"].max())
    assert np.abs(np.interp(used["t_h"], *curve.T) - used["od600"]).max() < 0.05


def test_the_legend_names_only_dots_that_are_there(draw):
    _, _, lines = draw("growth_curve", *with_od600(0.95, 0.97))  # both too close to the instrument's limit
    assert list(lines) == ["Near instrument limit"]


def test_readings_are_only_called_excluded_when_there_is_a_fit(draw):
    ax, _, lines = draw("growth_curve", *CASES["never diluted"])
    assert "Near instrument limit" in lines and "Logistic fit" not in lines
    assert "OD600 over time" in texts(ax)


def test_a_flat_culture_looks_flat(draw):
    ax, table, _ = draw("growth_curve", *CASES["flat"])
    assert ax.get_ylim()[0] == 0 and ax.get_ylim()[1] >= table["od600"].max() * 1.04  # no dot is cut off
    ax, _, lines = draw("specific_growth_rate", *CASES["flat"])
    assert np.ptp(ax.get_ylim()) >= 0.99 and list(lines) == ["OD600"]
    assert np.isclose(np.mean(ax.get_ylim()), np.mean(lines["OD600"][:, 1]), atol=0.05)  # in the middle


def test_the_growth_rate_line_runs_through_its_samples(draw):
    _, table, lines = draw("specific_growth_rate")
    (t0, y0), (t1, y1) = lines["μmax fit (samples 1–3)"]
    first = table.iloc[:3]
    assert (t0, t1) == (first["t_h"].iloc[0], first["t_h"].iloc[-1])
    assert np.isclose(np.interp(first["t_h"].mean(), [t0, t1], [y0, y1]), first["ln_od"].mean())


def test_a_missing_ph_leaves_no_gap_and_no_wrong_label(draw):
    ax, table, lines = draw("ph", ("process", 4, "ph_meter", ""), ("process", 9, "ph_probe", ""))
    assert [len(lines[name]) for name in ("Bioreactor probe", "Bench pH meter")] == [8, 8]
    ends = {label.get_text(): label.xy for label in ax.texts if label.get_text() in ("Probe", "Meter")}
    assert ends["Probe"] == tuple(table[["t_h", "ph_probe"]].iloc[7]) and ends["Meter"][0] == table["t_h"].iloc[8]
    _, _, lines = draw("ph", ("process", range(1, 10), "ph_meter", ""))
    assert "Bench pH meter" not in lines


def test_charts_of_one_sample_have_room_and_no_invented_numbers(draw):
    ax, _, _ = draw("ph", *CASES["one sample"])
    assert ax.get_xlim()[1] > 1  # the labels stand right of the dot
    for name in charts_for(analyze(edited_record(*CASES["one sample"]))):
        ax, _, _ = draw(name, *CASES["one sample"])
        assert not any("nan" in text for text in texts(ax))
    ax, _, _ = draw("pellet_vs_od", *CASES["one sample"])
    assert "Wet pellet from 1 mL culture, recomputed from tube weights" in texts(ax)  # no correlation


@pytest.mark.parametrize("in_report", [True, False])
@pytest.mark.parametrize("name", [name for name in CASES if "pellet_vs_od" in charts_for(review(name)[2])])
def test_the_number_of_a_sample_covers_no_dot_and_no_other_number(name, in_report):
    kin = review(name)[2]
    with plt.rc_context(rc_params("classic", in_report)):
        fig = ALL_CHARTS["pellet_vs_od"].__wrapped__(kin, get_theme(None), in_report)
        fig.canvas.draw()
        ax = fig.axes[0]
        dots, reach = ax.transData.transform(ax.lines[0].get_xydata()), 3 * fig.dpi / 72
        numbers = [text.get_window_extent() for text in ax.texts if re.fullmatch(r"S\d+", text.get_text())]
        assert len(numbers) == len(dots)
        for i, box in enumerate(numbers):
            assert not any(box.x0 - reach < x < box.x1 + reach and box.y0 < y < box.y1 for x, y in dots), i
            assert not any(box.overlaps(other) for other in numbers[i + 1:]), i
            assert box.x0 >= 0 and box.x1 <= fig.bbox.x1  # and it stands on the picture
        plt.close(fig)


@pytest.mark.parametrize("name", CASES)
def test_a_small_chart_leaves_its_title_and_its_note_to_the_report(name):
    kin = review(name)[2]
    drawn = charts_for(kin)
    panels = chart_panels(kin)
    assert [plot for *_, plot in panels if plot] == list(drawn.values())
    for title, note, description, plot in panels:
        assert title and description and note.endswith(".")
        assert (plot is None) == (note in NO_CHART.values())
    assert len({note for _, note, _, _ in panels}) == len(panels)  # a reason is given once
    for chart, plot in drawn.items():
        with plt.rc_context(rc_params("classic", in_report=True)):
            fig = plot.__wrapped__(kin, get_theme(None), True)
            assert tuple(fig.get_size_inches()) == CHART_SIZE_IN_REPORT
            assert not fig.axes[0].get_title(loc="left") and fig.legends and not fig.axes[0].get_legend()
            fig.canvas.draw()
            legend = fig.legends[0].get_window_extent()
            assert legend.x0 >= 0 and legend.x1 <= fig.bbox.x1 + 1, chart  # the key isn't cut off
            assert legend.y0 >= fig.axes[0].get_window_extent().y1 - 1  # and covers no dot
            plt.close(fig)


def test_every_look_draws_the_same_numbers():
    kin = review("sample")[2]
    for name, plot in charts_for(kin).items():
        lines = [[line.get_xydata() for line in plot.__wrapped__(kin, theme, True).axes[0].lines] for theme in THEMES.values()]
        assert all(np.array_equal(a, b, equal_nan=True) for look in lines[1:] for a, b in zip(lines[0], look, strict=True)), name
        plt.close("all")
