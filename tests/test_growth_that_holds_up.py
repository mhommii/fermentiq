"""Growth results from incomplete and unusual records: every number is right, or left out with the reason.

The findings are always shown, whatever the growth results are.
"""

import io
import random
import re
import zipfile
from functools import cache
from html import unescape

import numpy as np
import openpyxl
import pymupdf
import pytest

from edited_record import ALL_SAMPLES, FIELDS, edited_pdf, edited_record, with_od600
from fermentiq import live_charts, webview
from fermentiq.__main__ import process
from fermentiq.charts import ALL_CHARTS, charts_for
from fermentiq.checks import run_checks
from fermentiq.exports import build_chart_zip, build_excel, build_pdf
from fermentiq.html_report import build_html_report
from fermentiq.kinetics import analyze, growth_table, in_order
from fermentiq.report import (headline, interpretation, key_figures, ph_comparison, questions_for_review, run_id,
                              run_size, run_title, sample_note)

TAKEN = range(1, 10)  # the samples that are filled in
HOURS = np.array([0, 47, 98, 144, 191, 241, 288, 333, 362]) / 60  # when they were taken
NOISE = np.array([3, -4, 2, -1, 4, -2, 1, -3, 2]) / 1000  # what a spectrophotometer does to a reading
ON_SCREEN = {"growth_curve": live_charts.growth, "specific_growth_rate": live_charts.ln_od, "ph": live_charts.ph,
             "pellet_vs_od": live_charts.pellet}
NEVER_SHOWN = re.compile(r"\b(nan|NaN|NaT|inf|Infinity|null)\b|None(?!\. No open questions)")


def culture(od600):
    return with_od600(*np.round(od600 + NOISE[:len(od600)], 3))


def without(table, *fields, samples=TAKEN):
    return [(table, samples, field, "") for field in fields]


def only_samples(last):
    return [(table, range(last + 1, 13), "*", "") for table in FIELDS]


NO_TIMES = without("process", "clock_time", "time_point") + without("od", "time_point")
OUT_OF_ORDER = "its time is out of order"
CASES = {
    "sample": [],
    "one OD600 blank": without("od", "a_raw_1", samples=4),
    "first OD600 blank": without("od", "a_raw_1", samples=1),
    "last time blank": without("process", "clock_time", "time_point", samples=9) + without("od", "time_point", samples=9),
    "no OD600 page": [("od", ALL_SAMPLES, "*", "")],
    "no process page": [("process", ALL_SAMPLES, "*", "")],
    "only pellets": [("od", ALL_SAMPLES, "*", ""), ("process", ALL_SAMPLES, "*", "")],
    "no times": NO_TIMES,
    "no weights": without("pellets", "tube_g", "tube_pellet_g", "pellet_g"),
    "no pH": without("process", "ph_probe", "ph_meter"),
    "one sample": only_samples(1),
    "two samples": only_samples(2),
    "three samples": only_samples(3),
    "flat": culture(np.full(9, 0.2)),
    "dying": culture(0.8 * np.exp(-0.2 * HOURS)),
    "too slow to tell": culture(0.2 * np.exp(0.06 * HOURS)),  # a doubling takes 12 hours
    "levelling off": culture(1.3 / (1 + 12 * np.exp(-1.2 * HOURS))),
    "still growing": culture(0.05 * np.exp(0.6 * HOURS)),
    "waits, then grows": culture(0.05 * np.exp(0.7 * np.clip(HOURS - 2.5, 0, None))),
    "grows, then dies": culture(0.07 * np.exp(0.7 * np.minimum(HOURS, 3.5) - 0.5 * np.clip(HOURS - 3.5, 0, None))),
    "never diluted": [("od", range(7, 10), field, text)
                      for field, text in (("df_1", "1"), ("a_corrected_1", "N/A"), ("notes", "N/A"))],
}


@cache
def review(name):
    record = edited_record(*CASES[name])
    return record, run_checks(record), analyze(record)


# ---------- the sample itself ----------

def test_the_samples_results_have_not_changed():
    _, _, kin = review("sample")
    mu, fit = kin["mu_max"], kin["logistic"]
    assert (mu["first_sample"], mu["last_sample"], fit["excluded_samples"]) == (1, 3, [5, 6])
    assert [round(x, 4) for x in (mu["mu_max_per_h"], mu["r2"], mu["doubling_time_min"])] == [0.8027, 0.9914, 51.8102]
    assert [round(x, 4) for x in (fit["K_od"], fit["od0"], fit["r_per_h"], fit["r2"])] == [1.4117, 0.1910, 0.9812, 0.9984]
    assert kin["rates"]["mu_per_h"].round(4).tolist() == [0.9394, 0.6802, 0.3899, 0.1518, 0.0293, 0.3595, 0.0823, -0.0447]
    assert kin["rates"]["phase"].tolist() == ["exponential"] * 2 + ["deceleration"] * 2 + [
        "stationary", "deceleration", "deceleration", "stationary"]
    assert set(kin["table"]["left_out"]) == set(kin["table"]["time_note"]) == {""}


# ---------- which reading and which time a sample gets ----------

S8 = 1.404  # sample 8 was diluted: 1.054 undiluted, 0.702 at a dilution factor of 2


@pytest.mark.parametrize("changes, od600, flag, left_out", [
    ({}, S8, "", ""),
    ({"df_1": "1:2"}, S8, "", ""),
    ({"df_1": "1:2", "a_corrected_1": "", "notes": "0.702"}, None, "", "diluted, but no corrected OD600"),
    ({"a_corrected_1": ""}, S8, "", ""),  # worked out from the notes
    ({"a_corrected_1": "1.504"}, S8, "", ""),  # a wrong calculation is a finding, not a result
    ({"notes": ""}, S8, "", ""),
    ({"a_corrected_1": "", "notes": ""}, None, "", "diluted, but no corrected OD600"),
    ({"df_1": ""}, S8, "", ""),
    ({"df_1": "", "a_corrected_1": "", "notes": ""}, 1.054, "possibly underestimated", ""),
    ({"df_1": "1", "a_corrected_1": "N/A", "notes": ""}, 1.054, "possibly underestimated", ""),
    ({"df_1": "1", "a_corrected_1": "1.504", "notes": ""}, 1.054, "possibly underestimated", ""),  # nothing to correct
    ({"df_1": "1", "a_corrected_1": "N/A", "a_raw_1": "0.899"}, 0.899, "", ""),
    ({"df_1": "1", "a_corrected_1": "N/A", "a_raw_1": "0.900"}, 0.9, "possibly underestimated", ""),
    ({"df_1": "1", "a_corrected_1": "N/A", "a_raw_1": ""}, None, "", "no clear OD600 reading"),
    ({"df_1": "1", "a_corrected_1": "N/A", "a_raw_1": "0.64 0.66"}, None, "", "no clear OD600 reading"),
    ({"df_1": "1", "a_corrected_1": "1.404", "a_raw_1": ""}, S8, "possibly underestimated", ""),
    ({"df_1": "1", "a_corrected_1": "N/A", "a_raw_1": "0.000"}, 0, "", "its OD600 isn't above 0"),
])
def test_the_od600_of_a_sample(changes, od600, flag, left_out):
    kin = analyze(edited_record(*(("od", 8, field, text) for field, text in changes.items())))
    row = kin["table"].set_index("sample").loc[8]
    assert row["od600"] == pytest.approx(np.nan if od600 is None else od600, nan_ok=True)
    assert (row["od_flag"], row["left_out"]) == (flag, left_out)
    others = kin["table"][kin["table"]["sample"] != 8]
    assert set(others["left_out"]) == {""}


@pytest.mark.parametrize("changes, minutes, note, left_out", [
    ([], 144, "", ""),
    ([("process", "clock_time", "")], 143, "time from the time point", ""),
    ([("process", "clock_time", ""), ("process", "time_point", "")], 143, "time from the time point", ""),  # the OD page's
    ([("process", "*", "")], 143, "time from the time point", ""),
    ([("process", "clock_time", ""), ("process", "time_point", ""), ("od", "time_point", "")], None, "", "no clear time"),
    ([("process", "clock_time", ""), ("process", "time_point", "T=1430 min"), ("od", "time_point", "")], None, "",
     OUT_OF_ORDER),
    ([("process", "clock_time", ""), ("process", "time_point", "T=1430 min")], None, "", "its time differs between pages"),
    ([("process", "clock_time", ""), ("od", "time_point", "T=145 min")], 143, "time from the time point", ""),
    ([("process", "clock_time", ""), ("od", "time_point", "T=146 min")], None, "", "its time differs between pages"),
    ([("od", "time_point", "T=146 min")], 144, "", ""),  # the clock time settles it
    ([("process", "*", ""), ("od", "time_point", ""), ("od", "a_raw_1", "")], None, "",
     "no clear time and no clear OD600 reading"),
])
def test_the_time_of_a_sample(changes, minutes, note, left_out):
    kin = analyze(edited_record(*((table, 4, field, text) for table, field, text in changes)))
    row = kin["table"].set_index("sample").loc[4]
    assert row["t_min"] == pytest.approx(np.nan if minutes is None else minutes, nan_ok=True)
    assert row["t_h"] == pytest.approx(row["t_min"] / 60, nan_ok=True)
    assert (row["time_note"], row["left_out"]) == (note, left_out)


@pytest.mark.parametrize("values, sure", [
    ([], []), ([np.nan], []), ([4], [4]), ([0, 47, 98], [0, 47, 98]), ([0, np.nan, 98], [0, 98]),
    ([0, 47, 900, 144, 191], [0, 47, 144, 191]), ([0, 470, 98, 144, 191], [0, 98, 144, 191]),
    ([0, 47, 144, 98, 191], [0, 47, 191]),  # one of the two in the middle is wrong, but nothing shows which
    ([0, 47, 47, 191], [0, 191]), ([98, 47], []),
])
def test_only_times_that_are_surely_in_order_are_used(values, sure):
    assert [value for value, used in zip(values, in_order(values)) if used] == sure



@pytest.mark.parametrize("last, no_clock, time_points, minutes", [
    (4, [2, 3], {2: 900, 3: 950}, [0, None, None, 144]),  # longer than the whole run
    (4, [3, 4], {3: 10, 4: 20}, [0, 47, None, None]),  # shorter than the time before them
    (5, [3, 4], {3: 140, 4: 100}, [0, 47, None, None, 191]),  # one of the two is wrong, but nothing shows which
    (5, [3, 4], {3: 100, 4: 140}, [0, 47, 100, 140, 191]),
])
def test_a_time_point_has_to_fit_between_the_times_around_it(last, no_clock, time_points, minutes):
    record = edited_record(*only_samples(last), *without("process", "clock_time", samples=no_clock),
                           *((table, sample, "time_point", f"T={minute} min") for table in ("process", "od")
                             for sample, minute in time_points.items()))
    table = growth_table(record)
    assert [None if np.isnan(t) else t for t in table["t_min"]] == minutes
    assert table["left_out"].tolist() == ["" if t is not None else OUT_OF_ORDER for t in minutes]


def test_two_rows_that_were_swapped_are_both_left_out():
    times = {3: ("1209", "T=143 min"), 4: ("1123", "T=97 min")}
    changes = [("process", s, "clock_time", clock) for s, (clock, _) in times.items()]
    changes += [(table, s, "time_point", point) for s, (_, point) in times.items() for table in ("process", "od")]
    table = growth_table(edited_record(*changes)).set_index("sample")
    assert (table["left_out"] == OUT_OF_ORDER).tolist() == [s in (3, 4) for s in table.index]


def test_every_sample_has_a_row_wherever_it_was_written_down():
    changes = [("process", 3, "*", ""), ("od", 5, "*", ""), ("pellets", 7, "*", ""), *without("pellets", "*", samples=9)]
    table = growth_table(edited_record(*changes))
    assert table["sample"].tolist() == list(TAKEN)


# ---------- which results the readings can carry ----------

NO_RATE, NEEDS = "–", ("–", "needs a growth rate")
RESULTS = {  # growth rate per hour, maximum OD600 of the curve, what the page says under the highest reading
    "sample": (0.80, 1.41, None),
    "one OD600 blank": (0.80, 1.40, None),
    "first OD600 blank": (0.55, 1.42, None),
    "last time blank": (0.80, 1.42, None),
    "no process page": (0.87, 1.41, None),
    "no weights": (0.80, 1.41, None),
    "no OD600 page": ("too few usable samples", None, "no OD600 reading"),
    "only pellets": ("too few usable samples", None, "no OD600 reading"),
    "no times": ("too few usable samples", None, "highest reading"),
    "one sample": ("too few usable samples", None, "highest reading"),
    "two samples": ("too few usable samples", None, "highest reading"),
    "three samples": (0.80, None, "highest reading, still growing"),
    "flat": ("no steady growth", None, "highest reading"),
    "dying": ("no steady growth", None, "highest reading"),
    "too slow to tell": ("no steady growth", None, "highest reading"),
    "levelling off": (0.96, 1.30, None),
    "still growing": (0.61, None, "highest reading, still growing"),
    "waits, then grows": (0.70, None, "highest reading, still growing"),
    "grows, then dies": (0.70, None, "highest reading"),
    "never diluted": (0.80, None, "highest reading, may be too low"),
}


@pytest.mark.parametrize("name", RESULTS)
def test_a_result_is_given_only_when_the_readings_carry_it(name):
    growth, maximum, note = RESULTS[name]
    _, _, kin = review(name)
    rate, doubling, highest = key_figures(kin)
    if isinstance(growth, str):
        assert kin["mu_max"] is None and (rate, doubling) == ((NO_RATE, growth), NEEDS)
        assert set(kin["rates"]["phase"]) <= {""}
    else:
        assert kin["mu_max"]["mu_max_per_h"] == pytest.approx(growth, abs=0.03)
        assert kin["mu_max"]["doubling_time_min"] == pytest.approx(60 * np.log(2) / kin["mu_max"]["mu_max_per_h"])
        assert rate[0] == f"{kin['mu_max']['mu_max_per_h']:.2f} h⁻¹" and doubling[1] == "ln 2 ÷ μmax"
    if maximum:
        assert kin["logistic"]["K_od"] == pytest.approx(maximum, rel=0.03)
        assert highest == (f"{kin['logistic']['K_od']:.2f}", f"logistic fit, R² {kin['logistic']['r2']:.3f}")
    else:
        top = kin["table"]["od600"].max()
        assert kin["logistic"] is None and highest == ("–" if np.isnan(top) else f"{top:.2f}", note)


@pytest.mark.parametrize("readings, rate", [
    ([0.222, 0.225, 0.503, 0.551, 0.852], 0.52),  # no line fits perfectly, but one is straight enough
    ([0.103, 0.388, 0.519, 0.538], None),  # grew five times, but sampled too rarely to see a straight line
    ([0.194, 0.202, 0.204, 0.202], None),  # a perfect curve fits through this noise (R² 0.99)
    ([0.272, 0.650, 0.860], 0.70),  # and through any three samples
    ([0.169, 0.696, 0.054, 0.003, 0.171, 2.675, 0.004], 4.19),  # no curve can be fitted at all
    ([0.010, 0.014, 0.020, 1.764, 1.710, 1.723], 0.42),  # the best curve jumps to infinity between samples 3 and 4
    ([1.691, 1.084, 0.020, 0.033, 0.056, 0.097], 0.67),  # the best curve only falls
    ([0.122, 0.199, 0.582, 0.144, 0.569, 0.580, 0.514], 0.96),  # the best curve misses the readings
    ([0.110, 0.295, 0.531, 0.759, 0.796, 0.787, 0.899, 0.899, 0.805], 0.96),  # the curve ends below the readings
])
def test_no_curve_is_drawn_through_readings_that_do_not_show_one(readings, rate):
    kin = analyze(edited_record(*with_od600(*readings)))
    assert kin["logistic"] is None and key_figures(kin)[2][0] == f"{max(readings):.2f}"
    assert (kin["mu_max"] and kin["mu_max"]["mu_max_per_h"]) == (rate and pytest.approx(rate, abs=0.005))


@pytest.mark.parametrize("doubling_time", [40, 60, 90, 150])
def test_the_growth_rate_of_a_simulated_culture_is_right(doubling_time):
    mu = 60 * np.log(2) / doubling_time
    kin = analyze(edited_record(*culture(0.1 * np.exp(mu * HOURS[:6]))))
    assert kin["mu_max"]["mu_max_per_h"] == pytest.approx(mu, rel=0.08)
    assert kin["logistic"] is None  # nothing shows how high it would have grown


def test_a_culture_that_starts_very_small_has_a_maximum_too():
    fit = analyze(edited_record(*with_od600(0.006, 0.016, 0.037, 0.082, 0.182, 0.339, 0.567, 0.770, 0.846)))["logistic"]
    assert fit["K_od"] == pytest.approx(1.03, abs=0.01)


@pytest.mark.parametrize("reached, given", [(0.97, True), (0.9, True), (0.7, False), (0.5, False)])
def test_the_maximum_comes_from_the_curve_only_when_the_culture_nearly_reached_it(reached, given):
    maximum, start = 1.6, 0.05
    ratio = (maximum - start) / start
    speed = np.log(ratio * reached / (1 - reached)) / HOURS[-1]
    record = edited_record(*culture(maximum / (1 + ratio * np.exp(-speed * HOURS))))
    kin = analyze(record)
    assert (kin["logistic"] is not None) == given
    assert ("still growing" in interpretation(run_checks(record), kin)) == (not given)
    if given:
        assert kin["logistic"]["K_od"] == pytest.approx(maximum, rel=0.03)
    else:
        assert key_figures(kin)[2][1] == "highest reading, still growing"


def test_phases_are_named_after_what_the_culture_did():
    assert review("waits, then grows")[2]["rates"]["phase"].tolist() == ["lag"] * 3 + ["exponential"] * 5
    phases = review("grows, then dies")[2]["rates"]["phase"].tolist()
    assert phases[:4] == ["exponential"] * 4 and phases[-3:] == ["decline"] * 3


# ---------- what the reader is told ----------

@pytest.mark.parametrize("name, says", {
    "sample": ["from the start (no visible lag phase), at μmax ≈ 0.80 h⁻¹ (doubling every ~52 min)",
               "acidification may have limited growth", "so they were excluded from the logistic fit."],
    "one OD600 blank": ["from the start", "Left out of the growth results: S4 (no clear OD600 reading)."],
    "first OD600 blank": ["The culture grew exponentially from sample 2 on"],
    "waits, then grows": ["after a lag of about 2.4 h", "still growing at sample 9"],
    "still growing": ["still growing at sample 9, so its maximum OD600 isn't known yet."],
    "three samples": ["still growing at sample 3,"],
    "two samples": ["at least 3 samples with both a time and an OD600 reading, and this record has 2."],
    "no OD600 page": ["this record has none.", "S1–S9 (no clear OD600 reading)."],
    "flat": ["There is no growth rate to give. It takes at least 3 samples in a row in which OD600 rises at a steady "
             "rate, by at least half in all."],
    "no times": ["were read near the spectrophotometer's limit without dilution.", "S1–S9 (no clear time)."],
    "never diluted": ["Growth rates for intervals touching them are unreliable."],
}.items())
def test_the_observations_explain_it(name, says):
    _, findings, kin = review(name)
    text = interpretation(findings, kin)
    assert all(sentence in text for sentence in says)
    assert ("still growing" in text) == ("still growing" in key_figures(kin)[2][1])
    assert ("Left out of" in text) == (kin["table"]["left_out"] != "").any()
    assert ("excluded from the logistic fit" in text) <= (kin["logistic"] is not None)
    assert ("intervals touching" in text) <= (len(kin["rates"]) > 0)


def test_samples_are_left_out_by_reason():
    record = edited_record(*without("od", "a_raw_1", samples=[2, 4, 5]), ("od", 6, "a_raw_1", "0.000"))
    text = interpretation(run_checks(record), analyze(record))
    assert "Left out of the growth results: S2, S4–S5 (no clear OD600 reading); S6 (its OD600 isn't above 0)." in text


def test_growth_is_only_claimed_up_to_the_last_usable_sample():
    record = edited_record(*CASES["still growing"], ("od", 9, "a_raw_1", ""), ("od", 9, "a_corrected_1", ""),
                           ("od", 9, "notes", ""))
    assert "still growing at sample 8," in interpretation(run_checks(record), analyze(record))


@pytest.mark.parametrize("left_out, od_flag, time_note, note", [
    ("", "", "", ""), ("", "possibly underestimated", "", "Possibly underestimated"),
    ("", "", "time from the time point", "Time from the time point"),
    ("no clear OD600 reading", "", "time from the time point",
     "Left out: no clear OD600 reading; time from the time point"),
    ("no clear time", "possibly underestimated", "", "Left out: no clear time; possibly underestimated"),
])
def test_the_note_beside_a_sample(left_out, od_flag, time_note, note):
    assert sample_note({"left_out": left_out, "od_flag": od_flag, "time_note": time_note}) == note


@pytest.mark.parametrize("probe, meter, says", [
    ("6.50", "6.40", "The probe reads 0.10 higher"), ("6.40", "6.65", "The probe reads 0.25 lower"),
    ("6.50", "", "No sample has a reading from both the probe and the bench meter.")])
def test_the_ph_readings_are_compared(probe, meter, says):
    record = edited_record(("process", TAKEN, "ph_probe", probe), ("process", TAKEN, "ph_meter", meter))
    assert ph_comparison(analyze(record)["table"]).startswith(says)


def test_the_question_about_the_ph_needs_no_first_reading():
    record = edited_record(("process", 1, "ph_probe", ""))
    assert "pH fell from 6.7 to 5.4" in questions_for_review(run_checks(record), analyze(record)["table"])


def test_acidification_is_only_suspected_when_the_ph_fell():
    steady = [("process", sample, "ph_probe", f"{7 - sample / 100:.2f}") for sample in TAKEN]
    record = edited_record(*steady)
    text = interpretation(run_checks(record), analyze(record))
    assert "pH went from 7.0 to 6.9 by the end of the run." in text and "acidification" not in text


def test_the_highest_reading_is_not_called_growing_after_a_fall():
    readings = 0.05 * np.exp(0.6 * HOURS)
    readings[-2:] = [0.45, 0.55]  # lower than sample 7, but rising again
    kin = analyze(edited_record(*culture(readings)))
    assert kin["logistic"] is None and key_figures(kin)[2] == ("0.89", "highest reading")


def text_of(html):
    html = re.sub(r"<style>.*?</style>|data:image/png;base64,[^']*", " ", html, flags=re.DOTALL)
    html = html.replace("<span class='fq-wide'>", "")  # the rest of a word group, which a phone leaves out
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def page(record, findings, kin):
    """All the page says about a record, without the charts."""
    df = kin["table"]
    return text_of(webview.report_title(headline(record, kin), "x.pdf")
                   + webview.result_panel(findings, kin) + webview.findings_list(findings)
                   + webview.questions(findings, df) + webview.observations(findings, kin) + webview.sample_table(df)
                   + webview.rates_table(kin["rates"]) + ph_comparison(df))


def excel(record, findings, kin):
    book = openpyxl.load_workbook(io.BytesIO(build_excel(record, findings, kin)))
    return {sheet.title: [[cell.value for cell in row] for row in sheet.iter_rows()] for sheet in book}


@pytest.mark.parametrize("name", CASES)
def test_the_page_the_data_and_the_charts_of_an_unusual_record(name):
    record, findings, kin = review(name)
    counts = findings["severity"].value_counts()
    shown, sheets = page(record, findings, kin), excel(record, findings, kin)
    assert not NEVER_SHOWN.search(shown), NEVER_SHOWN.search(shown)
    everywhere = " | ".join(str(value) for rows in sheets.values() for row in rows for value in row if value is not None)
    assert not NEVER_SHOWN.search(everywhere), NEVER_SHOWN.search(everywhere)
    assert f"{counts.get('critical', 0)} critical, {counts.get('major', 0)} major" in shown  # the findings, always
    assert len(sheets["Findings"]) == len(findings) + 1
    for value, note in key_figures(kin):
        assert f"{value} {note}" in shown

    summary = dict(sheets["Summary"][1:])
    if kin["mu_max"]:
        assert summary["μmax (1/h)"] == round(kin["mu_max"]["mu_max_per_h"], 4) and "Why there is no μmax" not in summary
    else:
        assert summary["μmax (1/h)"] == "–" and summary["Why there is no μmax"] in interpretation(findings, kin)
        assert "Doubling time (min)" not in summary
    if kin["logistic"]:
        assert summary["Max OD600, logistic K"] == round(kin["logistic"]["K_od"], 4) and "Max OD600" not in summary
    else:
        assert (summary["Max OD600"], summary["About this max OD600"]) == key_figures(kin)[2]
    minutes = kin["table"]["t_min"].iloc[-1]
    assert summary["Run length (min)"] == (round(minutes) if minutes > 0 else "–")
    notes = [row[-1] or "" for row in sheets["Samples"][1:]]
    assert notes == [sample_note(row) for _, row in kin["table"].iterrows()]
    phases = re.findall(r"S\d+ to S\d+ [−\d.]+ [–\d.]+ (\S+)", shown)
    assert phases == [phase.capitalize() or "–" for phase in kin["rates"]["phase"]]

    for chart in charts_for(kin):
        spec = ON_SCREEN[chart](kin).to_dict()
        assert "NaN" not in str(spec) and all(spec["datasets"].values())
        for layer in spec["layer"]:  # no axis without a length, or a dot has no place on it
            low, high = layer["encoding"]["x"].get("scale", {}).get("domain", (0, 1))
            assert low == 0 < high


@pytest.mark.parametrize("name", ["one OD600 blank", "no OD600 page", "only pellets", "two samples", "one sample", "flat",
                                  "still growing", "last time blank"])
def test_both_reports_and_the_images_of_an_unusual_record(name):
    record, findings, kin = review(name)
    pdf = " ".join(" ".join(page.get_text() for page in pymupdf.open(stream=build_pdf(record, findings, kin))).split())
    drawn = charts_for(kin)
    web = build_html_report(record, findings, kin)
    assert web.count("data:image/png") == len(drawn)
    assert zipfile.ZipFile(io.BytesIO(build_chart_zip(kin))).namelist() == [f"{chart}.png" for chart in drawn]
    counts = findings["severity"].value_counts()
    for report in (pdf, text_of(web)):
        assert not NEVER_SHOWN.search(report), NEVER_SHOWN.search(report)
        assert f"{counts.get('critical', 0)} critical, {counts.get('major', 0)} major" in report
        assert run_size(kin["table"]) in report
        for value, note in key_figures(kin):
            assert note in report and value in report
        for bullet in interpretation(findings, kin).splitlines():
            assert bullet.removeprefix("- ") in report
        for _, row in kin["table"].iterrows():
            assert sample_note(row) in report
        for chart, reason in (("growth_curve", "No growth chart: "), ("ph", "No pH chart: "),
                              ("pellet_vs_od", "No pellet chart: ")):
            assert report.count(reason) == (chart not in drawn)


@pytest.mark.parametrize("name, charts", {
    "sample": list(ALL_CHARTS), "one sample": list(ALL_CHARTS), "no pH": ["growth_curve", "specific_growth_rate", "pellet_vs_od"],
    "no weights": ["growth_curve", "specific_growth_rate", "ph"], "no OD600 page": ["ph"], "only pellets": [],
    "no times": ["pellet_vs_od"]}.items())
def test_a_chart_needs_numbers(name, charts):
    assert list(charts_for(review(name)[2])) == charts


def test_the_length_of_a_run():
    assert run_size(review("sample")[2]["table"]) == "9 samples over 362 minutes"
    assert run_size(review("one sample")[2]["table"]) == "1 sample"
    assert run_size(review("last time blank")[2]["table"]) == "9 samples"  # it was longer than 333 minutes
    record, _, kin = review("last time blank")
    assert "Bioreactor, 9 samples. File: x.pdf" in webview.report_title(headline(record, kin), "x.pdf")
    assert "Bioreactor, 1 sample. File:" in page(*review("one sample"))


def test_the_run_date_comes_from_any_page_that_has_one():
    assert run_id(edited_record(("process", [1, 2], "date", ""))) == "group-a_2026-10-02"
    assert run_id(review("no process page")[0]) == "group-a_2026-10-02"
    assert run_title(*review("no process page")[::2])[3] == "02 Oct 2026"
    assert run_id(review("only pellets")[0]) == "group-a"
    assert run_title(*review("only pellets")[::2])[3] == ""


def test_the_title_leaves_out_what_the_record_does_not_say():
    record, _, kin = review("sample")
    assert "".join(headline(record, kin)[1:]) == "E. coli in a BioFlo 120 Bioreactor, 9 samples over 362 minutes."
    assert headline(*review("only pellets")[::2]) == ("Group A", "E. coli", " in a BioFlo 120 Bioreactor, 9 samples.")
    bare = edited_record(*CASES["only pellets"])
    bare.header.update(equipment="", group_id="")
    assert headline(bare, kin) == ("Batch record", "E. coli", ", 9 samples over 362 minutes.")
    bare.header["organism"] = ""
    assert headline(bare, kin) == ("Batch record", "", "Run, 9 samples over 362 minutes.")


@pytest.mark.parametrize("organism, species", [("E. coli K-12", "E. coli"), ("Escherichia coli", "Escherichia coli"),
                                               ("CHO cells", ""), ("yeast", "")])
def test_only_the_name_of_a_species_is_in_italics(organism, species):
    record = edited_record()
    record.header["organism"] = organism
    _, slanted, rest = headline(record, review("sample")[2])
    assert slanted == species and (slanted + rest).startswith(f"{organism} in a BioFlo")


def test_the_command_line_gives_the_reason(tmp_path):
    for name, expected in (("flat", "– (no steady growth)"), ("sample", "0.80")):
        pdf = tmp_path / f"{name}.pdf"
        pdf.write_bytes(edited_pdf(*CASES[name]))
        result = process(pdf, tmp_path / "out", set())
        assert result["mu_max"] == expected and result["report"].exists()
        assert len(list((result["report"].parent / "charts").glob("*.png"))) == 4


def test_whatever_is_written_in_the_form_the_review_is_complete():
    """40 records with random blanks and slips of the pen: no crash, and no number that isn't one."""
    pick = random.Random(7)
    slips = ["", "", "", "N/A", "?", "-", "0", "0.000", "-0.2", "1:2", "2x", "0,64", "12.5.3", "9999", "0930", "T=5 min", "1.40701.4070"]
    for _ in range(40):
        changes = [(table, pick.randint(1, 10), pick.choice(FIELDS[table]), pick.choice(slips))
                   for table in pick.choices(list(FIELDS), k=pick.randint(1, 40))]
        record = edited_record(*changes)
        findings, kin = run_checks(record), analyze(record)
        shown = page(record, findings, kin)
        assert not NEVER_SHOWN.search(shown), (changes, NEVER_SHOWN.search(shown))
        assert kin["mu_max"] is None or kin["mu_max"]["doubling_time_min"] > 0
        assert build_excel(record, findings, kin)
        for chart in charts_for(kin):
            assert "NaN" not in str(ON_SCREEN[chart](kin).to_dict())
