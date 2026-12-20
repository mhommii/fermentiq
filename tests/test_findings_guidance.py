"""Findings you can act on: every finding points to a page and says how to fix it."""

import io
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

from fermentiq.checks import page_span, run_checks
from fermentiq.exports import build_excel, build_pdf
from fermentiq.guidance import HOW_TO_FIX, how_to_fix
from fermentiq.html_report import ISSUE_NAMES, build_html_report
from fermentiq.kinetics import analyze
from fermentiq.parse_record import parse_record
from fermentiq.html_report import sample_label
from fermentiq.report import sample_sort_key, sort_by_sample

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "sample_batch_record.pdf"


@pytest.fixture(scope="module")
def record():
    return parse_record(SAMPLE)


@pytest.fixture(scope="module")
def findings(record):
    return run_checks(record)


def test_rows_remember_their_page(record):
    used = lambda df: df[df["used"]]
    assert set(used(record.process)["page"]) == {1, 3}
    assert set(used(record.pellets)["page"]) == {4, 5, 6}
    assert set(used(record.od)["page"]) == {9, 10}
    assert record.signatures["page"].notna().all()


def test_every_finding_has_a_page(findings):
    assert (findings["page"] != "").all()
    page = lambda check, sample: findings.loc[(findings["check"] == check)
                                              & (findings["sample"].astype(str) == sample), "page"].iloc[0]
    assert page("pellet_calc", "2") == "4"
    assert page("pellet_calc", "9") == "6"
    assert page("od_near_saturation", "5") == "9"
    assert page("time_cross_page", "3") == "1, 9"  # the two pages that disagree
    assert page("serial_blank", "-") == "1"


def test_page_span():
    assert page_span([4, 5, 6, 9]) == "4–6, 9"
    assert page_span([3, 1, 1]) == "1, 3"
    assert page_span([]) == ""


def test_every_check_has_how_to_fix():
    assert set(HOW_TO_FIX) == set(ISSUE_NAMES)
    assert all(text.endswith(".") and len(text) < 220 for text in HOW_TO_FIX.values())
    assert how_to_fix("unknown_check") == ""


def test_fix_and_page_in_every_report(record, findings):
    kin = analyze(record)
    html = build_html_report(record, findings, kin)
    assert "How to fix:" in html and "<th>Page</th>" in html
    sheet = openpyxl.load_workbook(io.BytesIO(build_excel(record, findings, kin)))["Findings"]
    headers = [c.value for c in sheet[1]]
    assert "Page" in headers and "How to fix" in headers
    assert sheet.cell(2, headers.index("How to fix") + 1).value == how_to_fix(findings["check"].iloc[0])
    assert build_pdf(record, findings, kin).startswith(b"%PDF")


def test_group_by_sample_order():
    samples = ["all", "10", "3, 4", "-", "2"]
    assert sorted(samples, key=sample_sort_key)[:3] == ["2", "3, 4", "10"]  # numbers in order, run-wide last


def test_group_by_sample_keeps_each_sample_together():
    findings = pd.DataFrame({"sample": ["3", "3, 4", "3", "all", "-", "all"],
                             "severity": pd.Categorical(["critical", "major", "minor", "major", "major", "minor"],
                                                        ["critical", "major", "minor"], ordered=True)})
    labels = list(sort_by_sample(findings, sample_label)["sample"].map(sample_label))
    groups = [g for i, g in enumerate(labels) if i == 0 or labels[i - 1] != g]
    assert len(groups) == len(set(groups)), labels  # no heading appears twice


def test_pages_point_only_to_the_failing_rows(findings):
    page = lambda check, recorded: findings.loc[(findings["check"] == check)
                                                & (findings["recorded"] == recorded), "page"].iloc[0]
    assert page("initials_unknown", "PL") == "1"  # not every page with a sample-3 signature
    assert page("date_format", "2/10/26") == "3"
    assert page("time_units", "number without unit") == "10"


def test_no_signatures_does_not_break_the_checks(record):
    from copy import deepcopy
    bare = deepcopy(record)
    bare.signatures = pd.DataFrame([])
    assert len(run_checks(bare))  # the other checks still run and find things
