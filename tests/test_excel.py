"""The Excel workbook: every finding as a list to work through, all the data, and sheets that are easy to read and print."""

import io
import re

import openpyxl
import pandas as pd
import pytest

from fermentiq.checks import run_checks
from fermentiq.exports import SEVERITY_COLORS, TO_FILL_IN, build_excel, field_name
from fermentiq.guidance import ISSUE_NAMES, how_to_fix
from fermentiq.report import sample_short
from edited_record import edited_record
from test_growth_that_holds_up import CASES, review

SHEETS = ["Summary", "Findings", "Samples", "Growth rates", "Process table", "Pellet and Gram stain table", "OD600 table",
          "Signatures", "Settings"]


def workbook(*reviewed):
    return openpyxl.load_workbook(io.BytesIO(build_excel(*reviewed)))


def rows(sheet):
    """The table on a sheet: one dictionary for every row."""
    names, *cells = sheet.iter_rows(values_only=True)
    return [dict(zip(names, row)) for row in cells]


@pytest.fixture(scope="module")
def sample():
    return workbook(*review("sample"))


@pytest.mark.parametrize("name", ["sample", "one sample", "only pellets"])
def test_every_sheet_is_easy_to_read_and_prints_one_page_wide(name):
    book = workbook(*review(name))
    assert book.sheetnames == SHEETS
    for sheet in book:
        assert sheet.freeze_panes == "A2" and sheet.print_title_rows == "$1:$1"  # the headings stay in view
        assert sheet.auto_filter.ref == (sheet.dimensions if sheet.max_column > 2 else None)
        assert sheet.sheet_properties.pageSetUpPr.fitToPage
        assert (sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight) == (1, 0)
        assert sheet.page_setup.orientation == "landscape" and str(sheet.page_setup.paperSize) == sheet.PAPERSIZE_A4
        assert "&P" in sheet.oddFooter.right.text
        for column in sheet.columns:
            head, *cells = column
            width = sheet.column_dimensions[head.column_letter].width
            assert head.font.b and not re.search(r"_|\b(raw|df|slpm)\b", head.value), head.value  # no names from the code
            assert max(map(len, head.value.split())) < width <= 72, head.value  # no word of a heading is torn apart
            assert all(cell.alignment.wrap_text and cell.alignment.vertical == "top" for cell in column)


def test_the_findings_are_a_list_to_work_through(sample):
    findings = review("sample")[1]
    listed = rows(sample["Findings"])
    assert len(listed) == len(findings) == 26
    for shown, (_, row) in zip(listed, findings.iterrows()):
        assert (shown["Severity"], shown["Issue"]) == (row["severity"].capitalize(), ISSUE_NAMES[row["check"]])
        assert (shown["Sample"], str(shown["Page"])) == (sample_short(row["sample"]), row["page"])
        assert (shown["Recorded"], shown["Should be"]) == (row["recorded"], row["expected"])
        assert (shown["Why it matters"], shown["How to fix"]) == (row["message"], how_to_fix(row["check"]))
        assert [shown[name] for name in TO_FILL_IN] == [None, None]
    assert listed[0]["Page"] == 4  # a number, so that pages sort in order
    for cell in sample["Findings"]["A"][1:]:
        assert cell.font.color.rgb.endswith(SEVERITY_COLORS[cell.value])


@pytest.mark.parametrize("name", CASES)
def test_fields_are_called_what_the_form_calls_them(name):
    fields = {field_name(field) for field in review(name)[1]["field"]}
    assert not any(re.search(r"_|\.|\b(od|ph|vs|raw)\b", field) for field in fields), fields


def test_the_name_of_a_field():
    assert field_name("pellet_g") == "Calculated pellet (g)"
    assert field_name("ph_probe vs ph_meter") == "pH reading (probe), pH measured (meter)"
    assert field_name("process.gas_slpm") == "Gas flow (SLPM)"
    assert field_name("od notes / corrected #2") == "Notes, Corrected #2"
    assert field_name("pellet table") == "Pellet and Gram stain table"


def test_all_the_data_is_there(sample):
    record, _, kin = review("sample")
    table = kin["table"]
    for shown, (_, row) in zip(rows(sample["Samples"]), table.iterrows(), strict=True):
        assert (shown["Sample"], shown["OD600"], shown["pH probe"]) == (row["sample"], row["od600"], row["ph_probe"])
        assert shown["Wet pellet (g)"] == pytest.approx(row["pellet_recomputed_g"], nan_ok=True) or pd.isna(
            row["pellet_recomputed_g"]) and shown["Wet pellet (g)"] is None
    assert len(rows(sample["Growth rates"])) == len(kin["rates"])
    assert len(rows(sample["Signatures"])) == len(record.signatures)
    for name, frame in (("Process table", record.process), ("Pellet and Gram stain table", record.pellets),
                        ("OD600 table", record.od)):
        used = frame[frame["used"]]
        shown = rows(sample[name])
        assert len(shown) == len(used)
        written = [str(value) for row in shown for value in row.values()]
        entries = used.filter(regex="^raw_").to_numpy().ravel()  # as they stand on the form
        assert all(entry in written for entry in entries if entry)
    first = rows(sample["OD600 table"])[6]
    assert first["Absorbance #1"] == "1.057" and first["Absorbance #1, as read"] == 1.057
    assert first["Corrected #1, as read"] == 1.32 and first["Absorbance #1 of the diluted sample"] == 0.66


def test_a_number_is_shown_with_its_usual_digits(sample):
    formats = {cell.value: sample["Samples"].cell(2, cell.column).number_format for cell in sample["Samples"][1]}
    assert (formats["OD600"], formats["pH probe"], formats["Time (min)"]) == ("0.000", "0.00", "0")
    date = {cell.value: cell.column for cell in sample["Findings"][1]}["Corrected on"]
    assert sample["Findings"].cell(2, date).number_format == "dd/mm/yy"  # the way the form asks for a date


def test_with_nothing_to_correct_the_workbook_says_so():
    record, findings, kin = review("sample")
    book = workbook(record, findings[:0], kin)
    assert book.sheetnames == SHEETS and [cell.value for cell in book["Findings"]["A"]] == ["Findings", "Nothing to correct."]
    summary = dict(book["Summary"].iter_rows(values_only=True))
    assert summary["Verdict"] == "Pass" and "Next step" not in summary


def test_an_empty_table_says_so():
    book = workbook(*review("only pellets"))
    assert [cell.value for cell in book["Process table"]["A"]] == ["Process table", "Nothing in this record."]


def test_a_formula_or_a_code_in_the_record_stays_text():
    record = edited_record(("process", 1, "notes", "=1+1"), ("process", 2, "notes", "&P\x07 @SUM(1)"))
    book = workbook(record, run_checks(record), review("sample")[2])
    notes = [row["Notes"] for row in rows(book["Process table"])]
    assert notes[:2] == ["=1+1", "&P @SUM(1)"]
    assert all(cell.data_type != "f" for sheet in book for row in sheet.iter_rows() for cell in row)
    assert book.properties.creator == "FermentIQ"
