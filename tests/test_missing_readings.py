"""What a cell says. Any clear way of writing a value is read; a missing or unclear one is reported, never guessed."""

import re
from math import isnan, nan

import pymupdf
import pytest
from edited_record import ALL_SAMPLES, FIELDS, SAMPLE, edited_pdf, edited_record

from fermentiq.checks import READINGS, run_checks
from fermentiq.html_report import build_html_report
from fermentiq.kinetics import analyze
from fermentiq.parse_record import (clock_to_minutes, dilution_factor, minutes_since_start, parse_record, printed_samples,
                                    time_to_minutes, to_number)
from fermentiq.safe_parse import UploadRejected, parse_upload
from fermentiq.settings import AnalysisSettings
from fermentiq.webview import findings_list

TAKEN = range(1, 10)  # the samples that are filled in


def whole_number(text):
    return to_number(text, whole=True)


# ---------- one cell ----------

READ = [
    (to_number, 0.64, ["0.640", "0,640", ".640", ",640", "OD600 = 0.640", "OD600 0.640", "0.640 (average of 3)", "0.640*"]),
    (to_number, 6.4, ["6.40", "6,40", "pH 6.4", "pH6.4", "~6.4", "6.40 PK 12/02/26", "6.40 PK 12FEB26 14:30", "6.40 (25 °C)",
                      "6.40 with meter #2"]),
    (to_number, 1.5267, ["1.5267g", "1.5267 g", "1,5267 g", "1.5267 g."]),
    (to_number, 37, ["37", "37.0 °C", "37°C", "37 ± 0.5"]),
    (to_number, 1.32, ["0.660 x 2 = 1.320"]),
    (to_number, -0.1305, ["-0.1305", "−0.1305", "1.4070 - 1.5375 = -0.1305"]),
    (to_number, 1.44, ["1,440"]), (whole_number, 1440, ["1,440", "1440 rpm"]), (whole_number, 250, ["250", "250.0", "250 rpm"]),
    (dilution_factor, 1, ["1", "1.0"]), (dilution_factor, 2, ["2", "2x", "x2", "1:2", "1/2", "1 in 2", "DF = 2", "1:2 (0.5 + 0.5 mL)"]),
    (time_to_minutes, 361, ["T= 361 min", "361", "T361", "361'"]), (time_to_minutes, 0, ["t = 0 min", "T0"]),
    (time_to_minutes, 90, ["1.5 h", "1 h 30 min", "1h30", "90 min (1.5 h)"]), (time_to_minutes, 1440, ["1,440 min", "24 h"]),
    (clock_to_minutes, 585, ["0945", "945", "09:45", "9.45", "9h45", "0945 h", "9:45 AM", "0945 PK 02/10/26"]),
    (clock_to_minutes, 873, ["1433", "2:33 PM", "2.33 p.m.", "14:33 PM"]), (clock_to_minutes, 5, ["0005", "12:05 AM"]),
]
UNCLEAR = [
    (to_number, ["", "N/A", "-", "?", "6.4 6.5", "6.4/6.5", "6.4-6.5", "0.6.40", "O.640", "l.057", "1.O57", "1.05\n7", "> 2.0",
                 "< 0.1", "12,345.6", "0.0032 0.0124 PK 12/02/26"]),
    (dilution_factor, ["", "1:1", "1+1", "2:1", "0.5", "0", "50%", "0.5 mL + 0.5 mL"]),
    (time_to_minutes, ["", "1:30", "T = ?", "360 min / 6 h"]),
    (clock_to_minutes, ["", "9", "0975", "2530", "0945 0950", "13:45 AM"]),
]


@pytest.mark.parametrize("read, value, text", [(read, value, text) for read, value, texts in READ for text in texts])
def test_a_clear_entry_is_read(read, value, text):
    assert read(text) == pytest.approx(value)


@pytest.mark.parametrize("read, text", [(read, text) for read, texts in UNCLEAR for text in texts])
def test_an_unclear_entry_is_never_guessed(read, text):
    assert isnan(read(text))


# ---------- the time of each sample ----------

CLOCK = [585, 632, 683, 729, 776, 826, 873, 918, 947]  # the sample record: 0945, 1032 ... 1547
TIME_POINT = [0, 46, 97, 143, 190, 240, 287, 332, 361]
SINCE_START = [0, 47, 98, 144, 191, 241, 288, 333, 362]
NIGHT = [(minutes + 720) % 1440 for minutes in CLOCK]  # the same run from 2145 to 0347


def but(values, new):
    return [new.get(sample, value) for sample, value in enumerate(values, start=1)]


@pytest.mark.parametrize("clock, time_point, expected", [
    (CLOCK, TIME_POINT, SINCE_START),
    (NIGHT, TIME_POINT, SINCE_START),
    (NIGHT, [nan] * 9, SINCE_START),
    (but(CLOCK, {4: nan}), TIME_POINT, but(SINCE_START, {4: nan})),
    (but(CLOCK, {1: nan}), TIME_POINT, [nan] + [minutes - 1 for minutes in SINCE_START[1:]]),
    (but(CLOCK, {1: 525}), TIME_POINT, [nan] + [minutes - 1 for minutes in SINCE_START[1:]]),  # 0845 for 0945
    (but(CLOCK, {4: 1329}), TIME_POINT, but(SINCE_START, {4: nan})),  # 2209 for 1209
    (but(CLOCK, {4: 1329}), [nan] * 9, but(SINCE_START, {4: nan})),
    (but(CLOCK, {9: 827}), [nan] * 9, but(SINCE_START, {9: nan})),  # 1347 for 1547: not the next day
    ([585, 632, 683], [0, 43, 91], [0, 47, 98]),  # time points that drift: 0 minutes is still the first sample
    (CLOCK, but(TIME_POINT, {4: 1430}), SINCE_START),  # the time point is wrong, not the clock
    (NIGHT, but(TIME_POINT, {4: 1430}), SINCE_START),
    (but(CLOCK, {7: 153, 8: 198, 9: 227}), TIME_POINT, but(SINCE_START, {7: nan, 8: nan, 9: nan})),  # 2:33 without PM
    ([540, 180, 1260, 540], [0, 1080, 2160, 2880], [0, 1080, 2160, 2880]),  # two days
    ([nan] * 3, [0, 46, 97], [nan] * 3),
], ids=["as written", "past midnight", "past midnight without time points", "S4 blank", "S1 blank", "S1 an hour early",
        "S4 ten hours late", "S4 late, no time points", "S9 two hours early, no time points", "drifting time points",
        "time point wrong", "time point wrong, past midnight",
        "12-hour clock", "two days", "no clock times"])
def test_minutes_keep_counting_up_from_the_start(clock, time_point, expected):
    assert minutes_since_start(clock, time_point) == pytest.approx(expected, nan_ok=True)


# ---------- the findings ----------

COLUMNS = ["check", "sample", "field", "recorded", "expected", "page"]


def rows(findings):
    return {tuple(map(str, row)) for row in findings[COLUMNS].itertuples(index=False)}


@pytest.fixture(scope="module")
def usual():
    return rows(run_checks(parse_record(SAMPLE)))


def new_findings(record, usual, settings=None):
    """What is reported on top of the sample's own findings. None of it may show a missing number as 'nan'."""
    findings = run_checks(record, settings)
    assert not re.search(r"\b(nan|inf)\b", " ".join(map(str, findings.to_numpy().ravel())))
    return sorted(rows(findings) - usual)


TABLE = {"process": "process", "pellet": "pellets", "od": "od"}  # name in checks.py -> field of a BatchRecord


@pytest.mark.parametrize("table, field", [(table, field) for table in READINGS for field in READINGS[table]])
def test_each_blank_reading_is_reported(table, field, usual):
    record = edited_record((TABLE[table], 4, field, ""))
    page = {"process": "1", "pellet": "5", "od": "9"}[table]
    found = new_findings(record, usual)
    missing = [row for row in found if row[0] == "missing_reading"]
    assert missing == [("missing_reading", "4", field, "blank", READINGS[table][field], page)]
    assert run_checks(record).set_index("check").loc["missing_reading", "severity"] == "major"
    # nothing else is said about the blank cell, though what is worked out from all samples can change a little
    assert {row[0] for row in found} <= {"missing_reading", "ph_offset", "pellet_vs_od", "inconsistent_terms", "od_corrected_na"}
    assert {"ph_offset", "pellet_vs_od", "time_units"} <= set(run_checks(record)["check"])


def test_a_reading_that_was_not_taken_has_no_dilution_factor(usual):
    assert edited_record().od["df_2"].isna().all()  # the sample has "N/A" there: the second reading was never taken
    record = edited_record(("od", 4, "a_raw_1", ""), ("od", 4, "df_1", "N/A"))
    assert [row[1:5] for row in new_findings(record, usual) if row[0] == "missing_reading"] == [
        ("4", "a_raw_1", "blank", "the OD600 reading")]


def test_an_unclear_entry_is_quoted(usual):
    record = edited_record(("process", 3, "ph_probe", "6.4 6.5"), ("process", 3, "temp_c", ""))
    assert [row[1:5] for row in new_findings(record, usual) if row[0] == "missing_reading"] == [
        ("3", "ph_probe", "6.4 6.5", "one clear value for the pH from the probe"), ("3", "temp_c", "blank", "the temperature")]
    assert run_checks(record).set_index("check").loc["missing_reading", "message"].nunique() == 1  # said once per page
    shown = findings_list(run_checks(record))
    assert "<span class='fq-paper'>6.4 6.5</span>" in shown  # what the record says is on paper; "blank" is our word
    assert "<span>blank</span>" in shown


def test_the_second_reading_can_be_left_out_but_not_unclear(usual):
    assert not new_findings(edited_record(("od", 4, "a_raw_2", "0.861"), ("od", 5, "a_corrected_2", "")), usual)
    record = edited_record(("od", 4, "a_raw_2", "0.8 61"), ("od", 8, "a_corrected_1", "1.4O4"))
    found = [row for row in new_findings(record, usual) if row[0] != "pellet_vs_od"]
    assert found == [("missing_reading", "4", "a_raw_2", "0.8 61", "one clear value for the second OD600 reading", "9"),
                     ("missing_reading", "8", "a_corrected_1", "1.4O4", "one clear value for the corrected OD600", "10")]


def test_a_reading_nobody_took_is_one_finding(usual):
    record = edited_record(("process", TAKEN, "ph_meter", "N/A"), ("process", 4, "ph_meter", ""),
                           ("process", TAKEN, "gas_slpm", "N/A"))
    assert new_findings(record, usual) == [
        ("missing_reading", "all", "ph_meter, gas_slpm", "N/A", "the pH from the meter and the gas flow", "1, 3")]
    unclear = edited_record(*(("process", sample, "gas_slpm", f"{sample} {sample + 1}") for sample in TAKEN))
    assert len(new_findings(unclear, usual)) == 9  # each of these entries has to be looked at


def test_weights_nobody_wrote_down_are_one_finding(usual):
    record = edited_record(*(("pellets", 4, name, "") for name in ("tube_g", "tube_pellet_g", "pellet_g")))
    assert ("missing_reading", "4", "tube_g, tube_pellet_g, pellet_g", "blank", "the weight of the empty tube, the weight of "
            "the tube with the pellet and the calculated pellet weight", "5") in new_findings(record, usual)


@pytest.mark.parametrize("table, name, readings, pages", [
    ("process", "process", "the clock time, temperature, pH and other readings", "1, 3"),
    ("pellets", "pellet", "the weights, quadrant streak and Gram stain", "4–6"), ("od", "od", "the OD600 reading", "9–10")])
def test_a_table_nobody_filled_in_is_one_finding(table, name, readings, pages, usual):
    record = edited_record((table, ALL_SAMPLES, "*", ""))
    found = [row for row in new_findings(record, usual) if row[0] != "initials_unknown"]
    assert found == [("missing_reading", "all", f"{name} table", "blank", readings, pages)]
    assert not [check for check in run_checks(record)["check"] if check.startswith("od_") and table == "od"]


def test_a_sample_missing_from_one_page_is_not_an_unused_row(usual):
    record = edited_record(("pellets", (4, 5), "*", ""), ("od", 9, "*", "N/A"))
    found = new_findings(record, usual)
    assert ("missing_reading", "4, 5", "pellet table", "blank", "the weights, quadrant streak and Gram stain", "5") in found
    assert ("missing_reading", "9", "od table", "N/A", "the OD600 reading", "10") in found
    assert not [row for row in found if row[0] == "unused_rows"]


def test_an_explained_gap_is_not_reported(usual):
    record = edited_record(("process", 4, "ph_meter", "not measured PK 12/02/26"), ("pellets", 3, "gram_observations", ""),
                           ("pellets", 5, "streak", "N/A"), ("od", (1, 2), "df_1", "N/A"), chosen={3: "N"})
    found = {row[0]: row[3] for row in new_findings(record, usual)}
    assert "missing_reading" not in found and "N/A" not in found["inconsistent_terms"]
    weights = edited_record(("pellets", 4, "tube_g", "not recorded"), ("pellets", 5, "tube_g", "ND"),
                            ("pellets", 6, "*", "not done"), ("pellets", 10, "streak", "not done"))
    assert {row[0] for row in new_findings(weights, usual)} == {"pellet_vs_od", "inconsistent_terms"}
    no_stain = edited_record(("pellets", TAKEN, "gram_observations", ""))
    assert not new_findings(no_stain, usual, AnalysisSettings(gram_type="not applicable"))


def test_rows_closed_with_na_are_fine_and_a_date_alone_is_no_sample(usual):
    closed = edited_record(*((table, (10, 11, 12), "*", "N/A") for table in FIELDS))
    assert not new_findings(closed, usual) and "unused_rows" not in set(run_checks(closed)["check"])
    dated = edited_record(("process", (10, 11, 12), "date", "02/10/26"))
    assert not new_findings(dated, usual)


def test_a_blank_date_is_named(usual):
    record = edited_record(("process", 4, "date", ""))
    assert new_findings(record, usual) == [("date_format", "4, 9", "date", "2/10/26, blank", "in the form DD/MM/YY",
                                            "1, 3")]


def test_a_blank_cell_is_not_also_missing_initials(usual):
    cell = "process", 4, "gas_slpm"  # the sample's one cell without the operator's initials
    assert "initials_missing" not in set(run_checks(edited_record((*cell, "")))["check"])
    assert "initials_missing" in set(run_checks(edited_record((*cell, "1.0 2.0")))["check"])  # that one is an entry
    record = edited_record((*cell, ""), ("od", 4, "a_raw_1", ""))
    sig = record.signatures
    sig.loc[(sig["table"] == "od") & (sig["sample"] == 4) & (sig["field"] == "a_raw"), ["operator", "verifier"]] = ""
    assert "initials_missing" not in set(run_checks(record)["check"])


def test_a_clock_time_that_cannot_be_right_is_flagged_alone(usual):
    late = edited_record(("process", 4, "clock_time", "2209"))
    assert new_findings(late, usual) == [
        ("time_vs_clock", "4", "clock_time", "2209", "about 1208, going by the time point", "1")]
    afternoon = edited_record(("process", 7, "clock_time", "2:33"), ("process", 8, "clock_time", "3:18 PM"))
    assert new_findings(afternoon, usual) == [("time_vs_clock", "7", "clock_time", "2:33", "1433", "3")]
    alone = edited_record(("process", TAKEN, "time_point", ""), ("process", 4, "clock_time", "2209"))
    assert ("time_vs_clock", "4", "clock_time", "2209", "a time between those of the samples around it", "1") in (
        new_findings(alone, usual))


def test_time_points_are_compared_without_a_clock_time(usual):
    record = edited_record(("process", 3, "clock_time", ""), ("process", 5, "time_point", "3.2 h"))
    assert [row[:5] for row in new_findings(record, usual)] == [
        ("missing_reading", "3", "clock_time", "blank", "the clock time"),
        ("time_cross_page", "3", "time_point", "91 min on OD page", "97 min on process page")]
    results = analyze(record)["table"].set_index("sample")
    assert results["t_min"].drop(3).tolist() == SINCE_START[:2] + SINCE_START[3:]
    assert results["left_out"][3] == "its time differs between pages"  # neither of the two is guessed to be right


def test_the_clock_time_decides_which_page_is_wrong(usual):
    wrong, right, place = "180 min on {} page", "143 min on {} page (clock: 144 min)", ("time_cross_page", "4", "time_point")
    for table, page, other in (("process", "process", "OD"), ("od", "OD", "process")):
        found = new_findings(edited_record((table, 4, "time_point", "T=180 min")), usual)
        assert (*place, wrong.format(page), right.format(other), "1, 9") in found


def test_other_ways_of_writing_change_no_result(usual):
    kin = analyze(parse_record(SAMPLE))
    record = edited_record(
        ("od", 3, "a_raw_1", ".640"), ("od", 4, "a_raw_1", "0,863"), ("od", 8, "df_1", "1:2"), ("od", 8, "notes", "2 x 0,702 = 1,404"),
        ("process", 3, "ph_probe", "6,40"), ("process", 9, "clock_time", "3:47 PM"), ("process", 5, "time_point", "3 h 10 min"))
    assert not [row for row in new_findings(record, usual) if row[0] != "blank_cells"]
    again = analyze(record)
    assert again["mu_max"] == kin["mu_max"] and again["logistic"]["K_od"] == pytest.approx(kin["logistic"]["K_od"])


def test_a_run_past_midnight_changes_no_result(usual):
    record = edited_record(*(("process", sample, "clock_time", f"{minutes // 60:02d}{minutes % 60:02d}")
                             for sample, minutes in zip(TAKEN, NIGHT)))
    assert not new_findings(record, usual)
    assert analyze(record)["mu_max"] == analyze(parse_record(SAMPLE))["mu_max"]


def test_wording_when_the_numbers_go_the_other_way(usual):
    record = edited_record(("process", TAKEN, "ph_probe", "5.00"), ("process", 5, "rpm", "300"))
    found = {row[0]: row[3] for row in new_findings(record, usual)}
    assert found == {"ph_offset": "probe lower by 0.21–1.65 (mean 0.68)", "setpoint_change": "250, 300"}
    both = edited_record(("process", 5, "ph_probe", "5.00"))
    assert [row[3] for row in new_findings(both, usual)] == ["probe up to 0.29 lower and 0.28 higher"]


# ---------- the PDF itself ----------

def test_an_edited_pdf_reads_like_the_edited_text():
    changes = [("process", 4, "temp_c", ""), ("process", 3, "ph_probe", "6,40"), ("process", 6, "clock_time", "1:46 PM"),
               ("od", 4, "a_raw_1", ""), ("od", 8, "df_1", "1:2"), ("pellets", 6, "*", "")]
    record = parse_upload(edited_pdf(*changes), "edited.pdf")
    assert run_checks(record).astype(str).equals(run_checks(edited_record(*changes)).astype(str))
    assert (run_checks(record)["check"] == "missing_reading").sum() == 3


def test_an_empty_form_gets_a_clear_message():
    with pytest.raises(UploadRejected, match="still empty: no sample has been filled in"):
        parse_upload(edited_pdf(*((table, ALL_SAMPLES, "*", "") for table in FIELDS)), "empty.pdf")


def test_a_missing_page_is_named_instead_of_mixing_up_the_samples():
    with pytest.raises(UploadRejected, match="page 1 of the record is missing"):
        parse_upload(edited_pdf(without_pages=[1]), "x.pdf")
    with pytest.raises(UploadRejected, match="pages 4 and 9 of the record are missing"):
        parse_upload(edited_pdf(without_pages=[4, 9]), "x.pdf")
    notes_only = parse_upload(edited_pdf(without_pages=[2]), "x.pdf")  # holds no table, so nothing gets mixed up
    findings = run_checks(notes_only)
    assert findings["severity"].value_counts().to_dict() == {"critical": 4, "major": 10, "minor": 12}
    assert findings.loc[findings["check"] == "pellet_calc", "page"].tolist() == ["4", "4", "6"]  # as printed on the form


@pytest.mark.parametrize("page, field, reason", [
    (3, "rpm", 'page 3 has no "Agitation" column'),
    (6, "comments", 'page 6 has no "Comments" column'),
    (9, "a_raw", 'page 9 has no "Absorbance" column'),  # not the corrected absorbance in its place
    (3, "clock_time", "the process table has no row for sample 7, though another table has readings for it"),
])
def test_a_heading_that_cannot_be_read_is_named(page, field, reason):
    with pytest.raises(UploadRejected, match=reason):
        parse_upload(edited_pdf(("heading", page, field, "")), "x.pdf")


def test_samples_have_the_number_printed_beside_them():
    entry = [None, "", None, "02/10/26", "T=0"]
    initials = [None, None, None, "Operator/Verifier\nPE /PI", None]
    def beside(*letters, date=None):
        return [None, "\n".join(letters), None, date, None]
    whole = beside(*"7elpmaS", date="02/10/26")
    in_pieces = [beside("0", date=""), beside(*"1elpma"), initials, beside("S")]
    assert printed_samples([whole, initials, *in_pieces, entry, initials, whole], 3, before=0) == [7, 10, 11, 7]
    assert printed_samples([entry, initials, entry], 3, before=6) == [7, 8]


def test_one_record_never_has_a_sample_twice():
    pdf = pymupdf.open(SAMPLE)
    pdf.insert_pdf(pymupdf.open(SAMPLE), from_page=2, to_page=2)  # page 3 again, with no page number that can be read
    pdf[-1].add_redact_annot(pdf[-1].search_for("Page 3 of 10")[0], fill=False)
    pdf[-1].apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    with pytest.raises(UploadRejected, match="sample 7 is in the process table twice"):
        parse_upload(pdf.tobytes(), "x.pdf")


def test_pages_in_another_order_give_the_same_findings():
    pdf = pymupdf.open(SAMPLE)
    pdf.select(list(reversed(range(len(pdf)))))
    assert run_checks(parse_upload(pdf.tobytes(), "x.pdf")).equals(run_checks(parse_record(SAMPLE)))


def test_two_records_in_one_file_are_not_mixed():
    pdf = pymupdf.open(SAMPLE)
    pdf.insert_pdf(pymupdf.open(SAMPLE))
    with pytest.raises(UploadRejected, match="same page of the record twice"):
        parse_upload(pdf.tobytes(), "two.pdf")


def test_reports_show_the_new_finding():
    record = edited_record(("process", 4, "temp_c", ""))
    html = build_html_report(record, run_checks(record), analyze(record))
    assert "Does a logbook or an instrument file have the readings that are missing" in html
    assert "Missing or unclear reading" in html
    assert "<span>blank</span> <span class='be'>should be</span> <span class=''>the temperature</span>" in html
