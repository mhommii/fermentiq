"""The app's pages, run without a browser."""

import re
import sys
from copy import deepcopy
from html import escape
from pathlib import Path

import pytest
from fpdf import FPDF
from streamlit.testing.v1 import AppTest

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
    page = "".join(block.value for block in app.html)
    findings = run_checks(record)
    assert f"{len(ISSUE_NAMES)} checks on every record" in page
    assert all(escape(name) in page for name in ISSUE_NAMES.values())
    for check, rows in findings.groupby("check"):
        assert f"<span>{escape(ISSUE_NAMES[check])}</span><span class='marks'>" in page
        assert f"{len(rows)} {rows['severity'].iloc[0]} in the sample" in page


def test_sample_record_opens_and_the_landing_page_comes_back(app):
    app.button(key="try_sample").click().run()
    assert not app.exception, app.exception
    assert app.query_params["view"] == "sample"  # the review has an address of its own
    assert any("Needs review" in e.value for e in app.error)  # the verdict banner, on the same page
    app.button(key="check_another").click().run()
    assert not app.exception, app.exception
    assert on_landing_page(app) and "view" not in app.query_params


def test_uploads_are_forgotten_when_the_visitor_goes_back(app):
    upload(app, ("record.pdf", SAMPLE.read_bytes()))
    assert app.query_params["view"] == "upload"
    assert app.session_state["submitted"] and app.session_state["records"]
    del app.query_params["view"]  # the browser's Back button
    app.run()
    assert on_landing_page(app)
    assert not app.session_state["submitted"] and not app.session_state["records"] and not app.session_state["analyses"]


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
    assert any("Pass" in box.value for box in app.success)


def test_files_with_the_same_name_can_both_be_opened(app):
    upload(app, ("record.pdf", SAMPLE.read_bytes()), ("record.pdf", other_pdf()))
    menu = app.sidebar.selectbox[0]
    assert menu.options == ["record.pdf", "record.pdf (2)"]
    assert any("Needs review" in box.value for box in app.error)
    menu.set_value("record.pdf (2)").run()
    assert "This doesn't look like a BioFlo 120 batch record: no process, pellet, OD600 table found." in plain(app.error[0].value)


def test_unexpected_errors_are_never_quoted(app, record, monkeypatch):
    def broken(*_):
        raise ValueError("could not convert 'text from the record' to float")
    monkeypatch.setattr(sys.modules["fermentiq.webapp"], "run_checks", broken)
    open_sample(app, record)
    assert "The file couldn't be read." in plain(app.error[0].value)
    assert not any("text from the record" in plain(text) for text in shown(app))


def test_web_addresses_in_a_record_never_become_links(app, record):
    hostile = deepcopy(record)
    hostile.header.update(organism=ADDRESSES, equipment=ADDRESSES, group_id=ADDRESSES, members=[ADDRESSES])
    hostile.notes = [{"page": 1, "text": ADDRESSES}]
    for column in ("operator", "verifier", "raw"):
        hostile.signatures[column] = ADDRESSES
    open_sample(app, hostile)
    assert sum("evil.example" in plain(text) for text in shown(app)) > 5  # the text is there, as plain text
    assert not links(app)


def test_a_web_address_in_a_file_name_never_becomes_a_link(app):
    name = "see http://evil.example me@evil.example.pdf"
    upload(app, (name, other_pdf()))
    assert name in plain(app.error[0].value).replace("\u2060", "")
    assert not links(app)


def shown(app):
    """Every text the page passes to Markdown."""
    kinds = ("markdown", "caption", "title", "header", "subheader", "error", "warning", "info", "success")
    return [element.value for kind in kinds for element in getattr(app, kind)]


def plain(text):
    return re.sub(r"\\(.)", r"\1", text)


def links(app):
    """Texts the browser would turn into links, apart from FermentIQ's own two."""
    texts = [plain(text).replace(GITHUB_URL, "").replace(LINKEDIN_URL, "") for text in shown(app)]
    return [text for text in texts if BECOMES_A_LINK.search(text)]
