"""The app's pages, run without a browser."""

import re
import sys
from base64 import b64encode
from copy import deepcopy
from hashlib import sha256
from html import escape
from pathlib import Path

import pytest
import streamlit
from fpdf import FPDF
from streamlit.testing.v1 import AppTest

from fermentiq import webview
from fermentiq.about import GITHUB_URL, LINKEDIN_URL
from fermentiq.checks import run_checks
from fermentiq.exports import build_excel, build_pdf
from fermentiq.guidance import ISSUE_NAMES
from fermentiq.html_report import TELLS_ITS_HEIGHT, build_html_report
from fermentiq.kinetics import analyze
from fermentiq.parse_record import parse_record
from fermentiq.report import SEVERITY_LABELS, SEVERITY_MEANINGS

from edited_record import edited_pdf, edited_record
from test_growth_that_holds_up import CASES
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
    for severity, label in SEVERITY_LABELS.items():  # and what each mark means
        assert f"</span>{label}: {SEVERITY_MEANINGS[severity]}</li>" in page(app)


def test_a_newcomer_can_see_the_form_before_uploading(app):
    """The link opens a copy of the sample, because Streamlit only gives out files from static/."""
    link = "app/static/sample_batch_record.pdf"
    assert any(f"[See the sample PDF]({link})" in caption.value for caption in app.caption)
    assert (ROOT / "static" / Path(link).name).read_bytes() == SAMPLE.read_bytes()


def test_sample_record_opens_and_the_landing_page_comes_back(app):
    app.button(key="try_sample").click().run()
    assert not app.exception, app.exception
    assert app.query_params["view"] == "sample"  # the review has an address of its own
    assert "Needs review" in page(app)
    assert [tab.label for tab in app.tabs] == ["Findings", "Record", "Questions", "Growth", "Process", "Report"]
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


def test_the_report_may_tell_the_app_how_high_it_is():
    """Its policy lets one script run, the one Streamlit adds to a page in a frame. Without it the report is a slit.

    If this fails after an update of Streamlit: put the new checksum in html_report.py and look at the Report tab.
    """
    code = next(Path(streamlit.__file__).parent.glob("static/static/js/IFrame.*.js")).read_text()
    script = re.search(r"`<script>(.*?)<\\/script>`", code, re.DOTALL)[1]
    message = re.search(r"\b\w+=`(streamlit:iframe:\w+)`", code)[1]
    script = re.sub(r"\$\{\w+\}", message, script)
    assert TELLS_ITS_HEIGHT == f"sha256-{b64encode(sha256(script.encode()).digest()).decode()}"


def test_only_the_latest_review_and_report_are_kept(app, record):
    # each report is about 500 KB, so trying every look and limit must not pile them up in the server's memory
    open_sample(app, record)
    app.selectbox(key="theme").set_value("lab").run()
    app.number_input(key="set_od_warning_level").set_value(0.98).run()
    assert len(app.session_state["analyses"]) == len(app.session_state["reports"]) == 1
    _, report = app.session_state["reports"]["sample"]
    assert "Look of this report: Lab / clinical." in report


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


def test_the_record_opens_on_its_worst_page_and_can_be_turned(app, record):
    open_sample(app, record)
    pages = app.segmented_control(key="page_of_sample")
    assert pages.options == ["1", "3", "4", "5", "6", "7", "9", "10"] and pages.value == 4
    assert "<h2>Pellet and Gram stain table</h2><p class='fq-key'>10 findings on this page</p>" in page(app)
    pages.set_value(9).run()
    assert not app.exception, app.exception
    assert "<h2>OD600 table</h2><p class='fq-key'>7 findings on this page</p>" in page(app)
    app.number_input(key="set_od_warning_level").set_value(0.98).run()  # one reading is now below this limit
    assert app.segmented_control(key="page_of_sample").value == 9  # the page that was open stays open
    assert "<h2>OD600 table</h2><p class='fq-key'>6 findings on this page</p>" in page(app)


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
    ("process", ["ph_meter", "ph_probe"], "No pH chart: no sample has both a time and a pH reading."),
    ("pellets", ["tube_g", "tube_pellet_g", "pellet_g"], "No pellet chart: no sample has both an OD600 reading and a "
                                                         "pellet weight that can be worked out.")])
def test_a_record_without_these_readings_still_opens(app, record, table, columns, note):
    bare = deepcopy(record)
    getattr(bare, table)[columns] = float("nan")
    open_sample(app, bare)
    assert note in page(app)
    report = re.sub(r"base64,[^']*", "", app.session_state["reports"]["sample"][1])
    assert "nan" not in re.findall(r"\w+", page(app) + report)


@pytest.mark.parametrize("name, figures, charts", [
    ("flat", ("– no steady growth", "– needs a growth rate", "0.20 highest reading"), 4),
    ("still growing", ("0.63 h⁻¹ S2–S4, R² 0.998", "66 min ln 2 ÷ μmax", "1.87 highest reading, still growing"), 4),
    ("one sample", ("– too few usable samples", "– needs a growth rate", "0.17 highest reading"), 4),
    ("no OD600 page", ("– too few usable samples", "– needs a growth rate", "– no OD600 reading"), 1),
    ("only pellets", ("– too few usable samples", "– needs a growth rate", "– no OD600 reading"), 0)])
def test_the_findings_are_shown_whatever_the_growth_results_are(app, name, figures, charts):
    record = edited_record(*CASES[name])
    findings = run_checks(record)
    open_sample(app, record)
    panel = re.search(r"<dl class='fq-figures'>(.*?)</dl>", page(app))[1]
    panel = re.sub(r"</?span[^>]*>", "", panel)
    values = re.findall(r"<dd class='value'>(.*?)</dd><dd class='note'>(.*?)</dd>", panel)
    assert [f"{value} {note}" for value, note in values] == list(figures)
    assert page(app).count("<li><span class='who'>") == findings["severity"].isin(["critical", "major"]).sum() > 0
    assert len(app.get("vega_lite_chart")) == charts
    images = next(button.proto for button in app.get("download_button") if button.proto.label == "Charts (images)")
    assert images.disabled == (charts == 0)
    assert page(app).count("No growth chart: ") == (charts < 2)  # said once, not under both headings
    assert ("Its steepest stretch gives μmax." in page(app)) == (name == "still growing")
    assert ("Growth rate between samples" in page(app)) == (name in ("flat", "still growing"))


@pytest.mark.parametrize("name, hollow", [
    ("sample", "Hollow dots (S5–S6) are too close to the instrument's limit to be used."),
    ("never diluted", "Hollow dots (S5–S9) are too close to the instrument's limit and probably too low."),
    ("flat", "")])
def test_hollow_dots_are_explained(app, name, hollow):
    open_sample(app, edited_record(*CASES[name]))
    assert hollow in page(app) and ("Hollow dots" in page(app)) == bool(hollow)


@pytest.mark.parametrize("name, below_the_curve", [("sample", True), ("flat", True), ("no OD600 page", False)])
def test_where_the_observations_stand(app, name, below_the_curve):
    """Without a growth chart they take the empty place beside the reason."""
    open_sample(app, edited_record(*CASES[name]))
    column = next(column for column in app.columns if any("What the run shows" in block.value for block in column.html))
    assert any("Growth curve</h2>" in block.value for block in column.html) == below_the_curve


def test_a_file_without_od600_readings_is_reviewed(app):
    """The whole way from a real PDF: until December 2026 this gave "The file couldn't be read"."""
    upload(app, ("no od.pdf", edited_pdf(*CASES["no OD600 page"])))
    assert not app.error and "Needs review" in page(app)
    assert "this record has none" in page(app) and "Missing or unclear reading" in page(app)


def test_files_with_the_same_name_can_both_be_opened(app):
    upload(app, ("record.pdf", SAMPLE.read_bytes()), ("record.pdf", other_pdf()))
    menu = app.radio(key="which_record")
    assert [plain(option) for option in menu.options] == ["record.pdf", "record.pdf (2)"]
    assert "Needs review" in page(app)
    menu.set_value(1).run()
    assert "This file couldn't be checked" in page(app) and "record.pdf (2)" in page(app)
    assert plain(app.error[0].value) == ("This doesn't look like a BioFlo 120 batch record: no process, pellet, "
                                         "OD600 table found.")


def test_several_files_are_listed_with_their_results(app, monkeypatch):
    webapp, read, said = sys.modules["fermentiq.webapp"], [], []
    parse, write = webapp.parse_upload, webapp.st.write
    monkeypatch.setattr(webapp, "parse_upload", lambda data, name: read.append(name) or parse(data, name))
    monkeypatch.setattr(webapp.st, "write", lambda text: said.append(plain(text)) or write(text))
    upload(app, ("a.pdf", SAMPLE.read_bytes()), ("b.pdf", other_pdf()))
    menu = app.radio(key="which_record")
    results = ["**4 critical**, 10 major, 12 minor", "**Couldn't be checked**"]
    assert menu.label == "Your 2 records" and list(menu.proto.captions) == results
    assert said == [f"a.pdf: {results[0]}", f"b.pdf: {results[1]}"]  # shown one by one while they are checked
    app.number_input(key="set_od_warning_level").set_value(0.85).run()  # one more reading is above this limit
    assert app.radio(key="which_record").proto.captions[0] == "**4 critical**, 11 major, 12 minor"
    app.radio(key="which_record").set_value(1).run()
    assert "This file couldn't be checked" in page(app)
    assert read == ["a.pdf", "b.pdf"]  # each file is read once, also one that can't be


def test_a_single_file_needs_no_list(app):
    upload(app, ("a.pdf", other_pdf()))
    assert not app.radio and "This file couldn't be checked" in page(app)


@pytest.mark.parametrize("severities, words", [
    (["critical", "minor", "minor"], "**1 critical**, 2 minor"), (["major"], "1 major"), ([], "Nothing to correct")])
def test_a_result_in_a_few_words(record, severities, words):
    from fermentiq.webapp import outcome
    findings = run_checks(record).head(len(severities)).assign(severity=severities)
    assert outcome({"findings": findings}) == words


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


def test_a_web_address_in_a_file_name_never_becomes_a_link(app, monkeypatch):
    name, said = "see http://evil.example me@evil.example.pdf", []
    monkeypatch.setattr(sys.modules["fermentiq.webapp"].st, "write", said.append)
    upload(app, (name, other_pdf()), (name, SAMPLE.read_bytes()))
    assert name in page(app)
    assert not links(app)
    assert len(said) == 2 and not any(BECOMES_A_LINK.search(plain(text)) for text in said)


def shown(app):
    """Every text the page passes to Markdown."""
    kinds = ("markdown", "caption", "title", "header", "subheader", "error", "warning", "info", "success")
    return ([element.value for kind in kinds for element in getattr(app, kind)]
            + [text for menu in app.radio for text in (*menu.options, *menu.proto.captions)])


def plain(text):
    return re.sub(r"\\(.)", r"\1", text)


def links(app):
    """Links on the page, apart from FermentIQ's own two. Markdown also makes them out of plain addresses."""
    addresses = re.findall(r"href=['\"]?([^'\" >]+)", page(app))
    return ([address for address in addresses if address not in (GITHUB_URL, LINKEDIN_URL)]
            + [text for text in shown(app) if BECOMES_A_LINK.search(plain(text))])
