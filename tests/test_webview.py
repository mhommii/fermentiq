"""The app's own page pieces: what they show must match the findings and the computed tables."""

import re
from html import unescape
from pathlib import Path

import numpy as np
import pytest

from fermentiq import webview
from fermentiq.checks import CORRECTED, is_correction, run_checks
from fermentiq.guidance import ISSUE_NAMES
from fermentiq.kinetics import analyze
from fermentiq.parse_record import parse_record
from fermentiq.report import SAMPLE_BASIS, SEVERITY_MEANINGS, checked_on, headline

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "sample_batch_record.pdf"


@pytest.fixture(scope="module")
def review():
    record = parse_record(SAMPLE)
    return record, run_checks(record), analyze(record)


def text(html):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", html)).split())


def rows(html):
    """The text of every table cell, row by row (without the head)."""
    body = html.split("<tbody>")[1]
    return [[text(cell) for cell in re.findall(r"<td[^>]*>(.*?)</td>", row)]
            for row in re.findall(r"<tr>(.*?)</tr>", body)]


def test_verdict_and_key_numbers(review):
    _, findings, kin = review
    shown = text(webview.result_panel(findings, kin))
    assert shown.startswith("Needs review 4 critical, 10 major and 12 minor findings.")
    assert f"{kin['mu_max']['mu_max_per_h']:.2f} h⁻¹" in shown and "0.80 h⁻¹" in shown
    assert f"{kin['mu_max']['doubling_time_min']:.0f} min" in shown
    assert f"Maximum OD600 {kin['logistic']['K_od']:.2f}" in shown


def test_title_reads_like_a_sentence(review):
    record, _, kin = review
    shown = webview.report_title(headline(record, kin), "run 7.pdf")
    assert "<i>E. coli</i>" in shown
    assert text(shown) == ("Group A, 02 Oct 2026 E. coli in a BioFlo 120 Bioreactor, 9 samples over 362 minutes. "
                           "File: run 7.pdf")


def test_only_a_wrong_number_is_struck_through(review):
    # striking a value through says "this other number is right", so it needs a number that was worked out
    _, findings, _ = review
    entries = re.findall(r"<li>.*?</li>", webview.findings_list(findings))
    struck = [entry for entry in entries if "fq-struck" in entry]
    corrections = [row for _, row in findings.iterrows() if is_correction(row)]
    assert len(struck) == len(corrections) > 0
    for row in corrections:
        assert any(f"fq-struck'>{row['recorded']}<" in entry and f"'right'>{row['expected']}<" in entry
                   for entry in struck)
    impossible = next(entry for entry in entries if "tube weights" in entry)
    assert "fq-struck" not in impossible


@pytest.mark.parametrize("group_by", ["Severity", "Page", "Sample"])
def test_every_finding_is_listed_once_however_it_is_grouped(review, group_by):
    _, findings, _ = review
    html = webview.findings_list(findings, group_by)
    assert html.count("<li>") == len(findings)
    heads = [text(head) for head in re.findall(r"<header>(.*?)</header>", html)]
    assert sum(int(re.search(r"(\d+) findings?", head)[1]) for head in heads) == len(findings)
    headings = [text(h) for h in re.findall(r"<h2>(.*?)</h2>", html)]
    assert len(headings) == len(set(headings))
    if group_by == "Severity":
        assert headings == ["Critical", "Major", "Minor"]
        assert all(head.endswith(f": {meaning}") for head, meaning in zip(heads, SEVERITY_MEANINGS.values()))
    else:  # in the order of the record, with whatever spans several pages or samples at the end
        numbers = [int(h.split()[1]) for h in headings[:-1]]
        assert numbers == sorted(numbers) and headings[-1].startswith("Several")


def test_an_issue_in_several_samples_is_explained_once(review):
    _, findings, _ = review
    assert webview.findings_list(findings).count("How to fix") == findings["check"].nunique()


def test_samples_and_pages_read_naturally():
    assert webview.sample_short("1, 2, 3, 5") == "S1–S3, S5"
    assert (webview.sample_short("all"), webview.sample_short("-")) == ("Run", "Record")
    assert [webview.pages(p) for p in ("4", "1, 9", "4–6")] == ["page 4", "pages 1, 9", "pages 4–6"]


def test_lists_of_checks_have_no_misspelled_names():
    assert webview.QUOTED <= set(ISSUE_NAMES) and CORRECTED <= webview.QUOTED


def test_tables_show_the_computed_values(review):
    _, _, kin = review
    table, rates = kin["table"], kin["rates"]
    shown = rows(webview.sample_table(table))
    assert [row[0] for row in shown] == [f"S{s}" for s in table["sample"]]
    assert [row[2] for row in shown] == [f"{od:.3f}" for od in table["od600"]]
    pellets = [f"{g * 1000:.1f}" if g == g else "–" for g in table["pellet_recomputed_g"]]
    assert [row[5] for row in shown] == pellets and "–" in pellets  # sample 2 has no possible weight
    shown = rows(webview.rates_table(rates))
    assert [row[1] for row in shown] == [f"{mu:.2f}".replace("-", "−") for mu in rates["mu_per_h"]]


def test_the_sample_table_says_where_its_numbers_come_from(review):
    assert f"Sample data {SAMPLE_BASIS} Sample Time (min)" in text(webview.sample_table(review[2]["table"]))


def test_the_samples_and_pages_of_an_entry_never_break_over_two_lines(review):
    narrow = re.findall(r"<span class='(?:who|page)'>(.*?)</span>", webview.findings_list(review[1]))
    assert "S1–\u2060S6" in narrow and not any(re.search(r"–(?!\u2060)", cell) for cell in narrow)


def test_the_time_of_a_check_names_its_time_zone():
    assert re.fullmatch(r"\d\d [A-Z][a-z]{2} \d{4}, \d\d:\d\d\u00a0\S+", checked_on())


def test_a_missing_reading_is_a_dash(review):
    _, _, kin = review
    table = kin["table"].assign(ph_meter=np.nan)
    assert {row[4] for row in rows(webview.sample_table(table))} == {"–"}
