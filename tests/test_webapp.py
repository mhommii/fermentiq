"""The app's pages, run without a browser."""

import re
import sys
from copy import deepcopy
from html import escape
from pathlib import Path

import pytest
from fpdf import FPDF
from streamlit.testing.v1 import AppTest

from fermentiq import webview
from fermentiq.about import GITHUB_URL, LINKEDIN_URL
from fermentiq.checks import run_checks
from fermentiq.exports import build_excel, build_pdf
from fermentiq.html_report import ISSUE_NAMES, build_html_report
from fermentiq.kinetics import analyze
from fermentiq.parse_record import parse_record

from test_hostile_input import ADDRESSES, BECOMES_A_LINK

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "samples" / "sample_batch_record.pdf"
pytestmark = pytest.mark.usefixtures("keep_loaded_modules")


@pytest.fixture(scope="module")
def record():
    return parse_record(SAMPLE)


@pytest.fixture
def app():
    """The landing page, as a visitor first sees it."""
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    assert not app.exception, app.exception
    return app


def other_pdf():
    pdf = FPDF()
    pdf.add_page()
    return bytes(pdf.output())


def upload(app, *files):
    for name, data in files:
        app.file_uploader(key="landing_uploads").upload(name, data, "application/pdf")
    app.run()
    app.button(key="submit").click().run()
    assert not app.exception, app.exception


def open_sample(app, record):
    """The sample review, with this record in place of the sample file."""
    app.session_state["records"] = {"sample": record}
    app.query_params["view"] = "sample"
    app.run()
    assert not app.exception, app.exception


def page(app):
    """All of the app's own HTML on the page."""
    return "".join(block.value for block in app.html)


def place(block, kind, path=()):
    """Where the first block of this kind stands on the page: its position in each block around it."""
    for position, child in sorted(getattr(block, "children", {}).items()):
        found = path + (position,) if child.type == kind else place(child, kind, path + (position,))
        if found:
            return found
    return ()


def on_landing_page(app):
    return [box.value for box in app.title] == ["Find the errors in a batch record before your reviewer does."]


def test_landing_page_offers_the_sample_until_a_file_is_chosen(app):
    assert on_landing_page(app)
    assert not app.sidebar.children  # everything is on the page itself
    assert [button.label for button in app.button] == ["Try the sample record"]
    app.file_uploader(key="landing_uploads").upload("a.pdf", b"%PDF-", "application/pdf").run()
    assert app.button(key="submit").label == "Check this record"
    box = app.file_uploader(key="landing_uploads")
    box.upload("a.pdf", b"%PDF-", "application/pdf").upload("b.pdf", b"%PDF-", "application/pdf").run()
    assert app.button(key="submit").label == "Check these 2 records"


def test_landing_page_lists_every_check_with_the_samples_results(app, record):
    findings = run_checks(record)
    assert f"{len(ISSUE_NAMES)} checks on every record" in page(app)
    assert all(escape(name) in page(app) for name in ISSUE_NAMES.values())
    for check, rows in findings.groupby("check"):
        assert f"<span>{escape(ISSUE_NAMES[check])}</span><span class='marks'>" in page(app)
        assert f"{len(rows)} {rows['severity'].iloc[0]} in the sample" in page(app)


def test_sample_record_opens_and_the_landing_page_comes_back(app):
    app.button(key="try_sample").click().run()
    assert not app.exception, app.exception
    assert app.query_params["view"] == "sample"  # the review has an address of its own
    assert "Needs review" in page(app)
    assert [tab.label for tab in app.tabs] == ["Findings", "Questions", "Growth", "Process", "Full report"]
    app.button(key="check_another").click().run()
    assert not app.exception, app.exception
    assert on_landing_page(app) and "view" not in app.query_params


def test_uploads_are_forgotten_when_the_visitor_goes_back(app):
    upload(app, ("record.pdf", SAMPLE.read_bytes()))
    assert app.query_params["view"] == "upload"
    kept = ("submitted", "records", "analyses", "reports")
    assert all(app.session_state[name] for name in kept)
    del app.query_params["view"]  # the browser's Back button
    app.run()
    assert on_landing_page(app)
    assert not any(app.session_state[name] for name in kept)


def test_a_refreshed_review_says_why_it_is_gone():
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    app.query_params["view"] = "upload"  # a refresh starts a new session, and the file is not in it
    app.run()
    assert on_landing_page(app)
    assert "FermentIQ doesn't keep files" in app.info[0].value


def test_settings_survive_a_visit_to_the_landing_page(app, record):
    open_sample(app, record)
    app.number_input(key="set_od_warning_level").set_value(0.98).run()
    app.button(key="check_another").click().run()
    app.button(key="try_sample").click().run()
    assert app.number_input(key="set_od_warning_level").value == 0.98
    app.button(key="reset_settings").click().run()
    assert app.number_input(key="set_od_warning_level").value == 0.9


def test_a_new_limit_changes_the_findings_at_once(app, record):
    open_sample(app, record)
    assert app.pills(key="severities").options == ["Critical 4", "Major 10", "Minor 12"]
    app.number_input(key="set_od_warning_level").set_value(0.98).run()
    assert app.pills(key="severities").options == ["Critical 4", "Major 9", "Minor 12"]


def test_only_the_latest_review_and_report_are_kept(app, record):
    # each report is about 300 KB, so trying every look and limit must not pile them up in the server's memory
    open_sample(app, record)
    app.selectbox(key="theme").set_value("lab").run()
    app.number_input(key="set_od_warning_level").set_value(0.98).run()
    assert len(app.session_state["analyses"]) == len(app.session_state["reports"]) == 1
    _, report = app.session_state["reports"]["sample"]
    assert "Lab / clinical theme" in report


def test_filters_choose_what_is_listed(app, record):
    open_sample(app, record)
    findings = run_checks(record)
    listed = lambda: page(app).count("<li><span class='who'>")
    assert listed() == findings["severity"].isin(["critical", "major"]).sum()  # what to correct first
    app.pills(key="severities").set_value(["minor"]).run()
    assert listed() == (findings["severity"] == "minor").sum()
    app.pills(key="group_by").set_value("Page").run()
    assert "<h2>Page 1</h2>" in page(app)
    app.pills(key="severities").set_value([]).run()
    assert "No findings of the kinds chosen above." in page(app)


def test_reviewing_the_sample_does_not_change_it(record):
    # one copy of the sample is shared by all visitors, so no check or report may write into it
    tables = ("process", "pellets", "od", "signatures")
    before = deepcopy(record)
    findings, kin = run_checks(record), analyze(record)
    build_html_report(record, findings, kin), build_excel(record, findings, kin), build_pdf(record, findings, kin)
    assert all(getattr(record, name).equals(getattr(before, name)) for name in tables)
    assert (record.header, record.notes) == (before.header, before.notes)


def test_a_filter_click_moves_nothing(app):
    # the browser keeps the open tab only while the tabs stay at the same place on the page
    app.button(key="try_sample").click().run()  # the first look at a record shows its progress
    before = place(app.main, "tab_container")
    app.pills(key="severities").set_value(["minor"]).run()
    assert before and place(app.main, "tab_container") == before
    app.run()
    assert place(app.main, "tab_container") == before


def test_record_with_nothing_to_flag_passes(app, record, monkeypatch):
    monkeypatch.setattr(sys.modules["fermentiq.checks"], "ALL_CHECKS", [])
    open_sample(app, record)
    assert "Pass</h2>" in page(app) and f"all {len(ISSUE_NAMES)} checks passed" in page(app)


@pytest.mark.parametrize("table, columns, note", [
    ("process", ["ph_meter"], "No sample has a reading from both the probe and the bench meter."),
    ("process", ["ph_meter", "ph_probe"], "No sample has a reading from both the probe and the bench meter."),
    ("pellets", ["tube_g", "tube_pellet_g", "pellet_g"], "No pellet weight can be worked out from this record.")])
def test_a_record_without_these_readings_still_opens(app, record, table, columns, note):
    bare = deepcopy(record)
    getattr(bare, table)[columns] = float("nan")
    open_sample(app, bare)
    assert note in page(app)
    report = re.sub(r"base64,[^']*", "", app.session_state["reports"]["sample"][1])
    assert "nan" not in re.findall(r"\w+", page(app) + report)


def test_files_with_the_same_name_can_both_be_opened(app):
    upload(app, ("record.pdf", SAMPLE.read_bytes()), ("record.pdf", other_pdf()))
    menu = app.selectbox(key="which_record")
    assert menu.options == ["record.pdf", "record.pdf (2)"]
    assert "Needs review" in page(app)
    menu.select("record.pdf (2)").run()
    assert "This file couldn't be checked" in page(app) and "record.pdf (2)" in page(app)
    assert plain(app.error[0].value) == ("This doesn't look like a BioFlo 120 batch record: no process, pellet, "
                                         "OD600 table found.")


def test_the_back_button_script_is_the_only_one(app, record):
    def scripts():
        return [block.value for block in app.html if block.proto.unsafe_allow_javascript]

    assert scripts() == [webview.BACK_BUTTON]
    open_sample(app, record)
    assert scripts() == [webview.BACK_BUTTON]
    code = "".join(path.read_text(encoding="utf-8") for path in (ROOT / "fermentiq").glob("*.py"))
    assert code.count("unsafe_allow_javascript") == 1


def test_unexpected_errors_are_never_quoted(app, record, monkeypatch):
    def broken(*_):
        raise ValueError("could not convert 'text from the record' to float")
    monkeypatch.setattr(sys.modules["fermentiq.webapp"], "run_checks", broken)
    open_sample(app, record)
    assert plain(app.error[0].value).startswith("The file couldn't be read.")
    assert not any("text from the record" in plain(text) for text in [*shown(app), page(app)])


def test_web_addresses_in_a_record_never_become_links(app, record):
    hostile = deepcopy(record)
    hostile.header.update(organism=ADDRESSES, equipment=ADDRESSES, group_id=ADDRESSES, members=[ADDRESSES])
    hostile.notes = [{"page": 1, "text": ADDRESSES}]
    for column in ("operator", "verifier", "raw"):
        hostile.signatures[column] = ADDRESSES
    open_sample(app, hostile)
    assert page(app).count("evil.example") > 5  # the text is there, as plain text
    assert not links(app)


def test_a_web_address_in_a_file_name_never_becomes_a_link(app):
    name = "see http://evil.example me@evil.example.pdf"
    upload(app, (name, other_pdf()))
    assert name in page(app)
    assert not links(app)


def shown(app):
    """Every text the page passes to Markdown."""
    kinds = ("markdown", "caption", "title", "header", "subheader", "error", "warning", "info", "success")
    return [element.value for kind in kinds for element in getattr(app, kind)]


def plain(text):
    return re.sub(r"\\(.)", r"\1", text)


def links(app):
    """Links on the page, apart from FermentIQ's own two. Markdown also makes them out of plain addresses."""
    addresses = re.findall(r"href=['\"]?([^'\" >]+)", page(app))
    return ([address for address in addresses if address not in (GITHUB_URL, LINKEDIN_URL)]
            + [text for text in shown(app) if BECOMES_A_LINK.search(plain(text))])
