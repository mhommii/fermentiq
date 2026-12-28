"""A batch record is untrusted text. Plant attacks in every text field and check that every output stays safe."""

import io
import re
import zipfile
from pathlib import Path

import pytest

from fermentiq.checks import run_checks
from fermentiq.exports import build_chart_zip, build_excel, build_pdf
from fermentiq.html_report import build_html_report
from fermentiq.kinetics import analyze
from fermentiq.parse_record import parse_record
from fermentiq.report import md_escape, md_list, questions_for_review, run_id
from fermentiq.settings import AnalysisSettings

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "sample_batch_record.pdf"
SCRIPT = "<script>alert(1)</script>"
FORMULA = '=HYPERLINK("http://evil.example","x")'
MARKDOWN = "![x](http://evil.example/p.png) [click](http://evil.example)"
ADDRESSES = "http://evil.example HTTPS://evil.example/x www.evil.example me@evil.example"
# what the page's Markdown turns into a link on its own, after it has removed the backslashes
BECOMES_A_LINK = re.compile(r"https?://|www\.|[-.\w+]@[-\w]", re.IGNORECASE)


@pytest.fixture(scope="module")
def hostile():
    record = parse_record(SAMPLE)
    record.header.update(organism=FORMULA + SCRIPT, equipment=SCRIPT + MARKDOWN, group_id=SCRIPT + "../../x")
    record.header["members"] = [FORMULA, SCRIPT]
    record.notes = [{"page": 1, "text": SCRIPT}, {"page": 2, "text": FORMULA}]
    sig = record.signatures
    for column in ("operator", "verifier", "raw"):
        sig[column] = [FORMULA if i % 2 else SCRIPT for i in range(len(sig))]
    settings = AnalysisSettings(organism=SCRIPT)
    return record, run_checks(record, settings), analyze(record, settings)


def test_html_report_escapes_everything(hostile):
    html = build_html_report(*hostile)
    assert "<script>alert" not in html
    assert "&lt;script&gt;alert" in html  # the text is still shown, just harmless


def test_excel_never_contains_formulas(hostile):
    workbook = zipfile.ZipFile(io.BytesIO(build_excel(*hostile)))
    sheets = "".join(workbook.read(n).decode() for n in workbook.namelist() if n.startswith("xl/worksheets/"))
    assert "<f>" not in sheets  # no cell is stored as a formula
    assert "=HYPERLINK" in sheets  # the text itself is kept


def test_pdf_and_charts_still_build(hostile):
    assert build_pdf(*hostile).startswith(b"%PDF")
    assert len(zipfile.ZipFile(io.BytesIO(build_chart_zip(hostile[2]))).namelist()) == 4


def test_markdown_escape_blocks_links_images_and_streamlit_syntax():
    shown = md_escape(MARKDOWN + " :red[x] :material/home: $x$ **b**\n# heading")
    for raw in ("![", "](", ":red[", ":material/", "$x$", "**", "\n"):
        assert raw not in shown


def test_web_and_mail_addresses_never_become_links():
    assert BECOMES_A_LINK.search(ADDRESSES)
    shown = re.sub(r"\\(.)", r"\1", md_escape(f"(see {ADDRESSES})"))
    assert not BECOMES_A_LINK.search(shown)
    assert shown.replace("\u2060", "") == f"(see {ADDRESSES})"  # it still reads the same


def test_review_questions_are_escaped_for_the_app(hostile):
    record, findings, kin = hostile
    findings = findings.copy()
    findings.loc[findings["check"] == "time_cross_page", "recorded"] = MARKDOWN
    shown = md_list(questions_for_review(findings, kin["table"]), numbered=True)
    assert "](" not in shown and shown.startswith("1. ")


@pytest.mark.parametrize("group", ["../../etc", "..\\..\\x", ".hidden", "/abs/path", "", "a" * 500])
def test_run_id_is_a_safe_file_name(group):
    record = parse_record(SAMPLE)
    record.header["group_id"] = group
    rid = run_id(record)
    assert rid and len(rid) <= 60
    assert set(rid) <= set("abcdefghijklmnopqrstuvwxyz0123456789_-")
    assert not rid.startswith((".", "-", "_"))


ODD_TEXT = {"very long": "X" * 3000, "emoji and CJK": "🧫細菌🦠" * 20, "control characters": "a\x00b\x07c\x1bd\x0be",
            "right-to-left override": "\u202eevil\u202c"}


@pytest.mark.parametrize("text", ODD_TEXT.values(), ids=ODD_TEXT.keys())
def test_every_export_survives_odd_text(text, caplog):
    record = parse_record(SAMPLE)
    record.header.update(organism=text, equipment=text, group_id=text)
    record.header["members"] = [text]
    record.notes = [{"page": 1, "text": text}]
    record.signatures["raw"] = text
    record.signatures["operator"] = text
    findings, kin = run_checks(record), analyze(record)
    with caplog.at_level("DEBUG"):
        assert build_pdf(record, findings, kin).startswith(b"%PDF")
        assert build_excel(record, findings, kin)[:2] == b"PK"
        assert "<html" in build_html_report(record, findings, kin).lower()
    record_chars = {ch for ch in text if not ch.isascii()}  # e.g. fpdf2 quoting characters its font lacks
    leaks = [r.getMessage() for r in caplog.records
             if text[:5] in r.getMessage() or record_chars & set(r.getMessage())]
    assert not leaks, "record text reached the log"
