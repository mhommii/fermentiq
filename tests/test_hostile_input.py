"""A batch record is untrusted text. Plant attacks in every text field and check that every output stays safe."""

import io
import re
import zipfile
from copy import deepcopy
from html.parser import HTMLParser
from pathlib import Path

import pytest

from fermentiq import live_charts, markup, webview
from fermentiq.about import GITHUB_URL, LINKEDIN_URL
from fermentiq.checks import run_checks
from fermentiq.exports import build_chart_zip, build_excel, build_pdf
from fermentiq.html_report import TELLS_ITS_HEIGHT, build_html_report
from fermentiq.kinetics import analyze
from fermentiq.parse_record import parse_record, read_values
from fermentiq.report import headline, md_escape, run_id, run_title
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
    for sample, text in ((1, SCRIPT), (2, FORMULA)):  # where a reading should be: quoted by the findings
        for table, field in ((record.process, "raw_date"), (record.process, "raw_temp_c"), (record.process, "raw_notes"),
                             (record.pellets, "raw_streak"), (record.pellets, "raw_gram_observations"),
                             (record.od, "raw_date"), (record.od, "raw_notes")):
            table.loc[table["sample"] == sample, field] = text
    record = read_values(record)
    settings = AnalysisSettings(organism=SCRIPT)
    return record, run_checks(record, settings), analyze(record, settings)


def test_the_web_report_shows_record_text_as_text(hostile):
    record, findings, kin = hostile
    attack = f"1.5'\"><img src=x onerror=alert(1)><a href='javascript:x'></style></title>{SCRIPT}"
    record = deepcopy(record)
    record.source = f"{attack.replace('/', '')}.pdf"
    findings = findings.astype({"recorded": str, "expected": str, "sample": str, "page": str})
    findings[["recorded", "expected", "message", "sample", "page"]] = attack
    html = build_html_report(record, findings, kin)
    page = Page(html)
    assert page.text.count(attack) >= 4 * len(findings)  # the text is still shown, just harmless
    assert page.tags <= {"html", "head", "meta", "title", "style", "body", "main", "header", "footer", "section",
                         "article", "div", "figure", "h1", "h2", "h3", "p", "ol", "ul", "li", "dl", "dt", "dd",
                         "span", "b", "i", "a", "img", "table", "thead", "tbody", "tr", "th", "td"}
    assert page.attributes <= {"lang", "charset", "http-equiv", "name", "content", "class", "scope", "tabindex", "role",
                               "aria-label", "src", "alt", "href", "target", "rel"}
    for picture in re.findall("<img.*?>", html):
        assert re.fullmatch(r"<img src='data:image/png;base64,[\w+/=]+' alt='[^'<>]*'>", picture)
    assert set(re.findall("<a [^>]*>", html)) == {
        f"<a href='{url}' target='_blank' rel='noopener noreferrer'>" for url in (GITHUB_URL, LINKEDIN_URL)}


def test_the_web_report_needs_nothing_from_outside_and_may_not_ask_for_it():
    record = parse_record(SAMPLE)
    html = build_html_report(record, run_checks(record), analyze(record))
    policy = re.search('<meta http-equiv="Content-Security-Policy" content="(.*?)">', html)
    rules = dict(rule.split(" ", 1) for rule in policy[1].split("; "))
    assert rules.pop("script-src") == f"'{TELLS_ITS_HEIGHT}'"  # one script of Streamlit, and no other can run
    assert rules == {"default-src": "'none'", "img-src": "data:", "font-src": "data:", "style-src": "'unsafe-inline'",
                     "base-uri": "'none'", "form-action": "'none'"}
    assert policy.start() < html.index("<style>") < html.index("<body>")  # a rule holds for what comes after it
    assert set(re.findall(r"url\((data:font/woff2;base64,)", html)) and "url(h" not in html and "@import" not in html
    assert len(re.findall(r"url\(", html)) == len(re.findall(r"url\(data:font/woff2;base64,", html)) == 9


def test_excel_never_contains_formulas(hostile):
    workbook = zipfile.ZipFile(io.BytesIO(build_excel(*hostile)))
    sheets = "".join(workbook.read(n).decode() for n in workbook.namelist() if n.startswith("xl/worksheets/"))
    assert "<f>" not in sheets  # no cell is stored as a formula
    assert "=HYPERLINK" in sheets  # the text itself is kept


def test_the_run_date_is_a_safe_title_and_file_name(hostile):
    record, _, kin = hostile
    assert run_title(record, kin)[3] == SCRIPT  # the date as it stands on the form
    assert set(run_id(record)) <= set("abcdefghijklmnopqrstuvwxyz0123456789_-")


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


class Page(HTMLParser):
    """Every tag and attribute a browser would find, and the text a reader would see."""
    def __init__(self, html):
        super().__init__()
        self.tags, self.attributes, self.text = set(), set(), ""
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        self.attributes |= {name for name, _ in attrs}

    def handle_data(self, data):
        self.text += data


def test_page_pieces_show_record_text_as_text(hostile):
    record, findings, kin = hostile
    attack = f"'\"><img src=x onerror=alert(1)><a href='javascript:x'>{SCRIPT}"
    findings = findings.astype({"sample": str, "page": str})
    findings[["recorded", "expected", "message", "sample", "page"]] = attack
    pieces = {
        "title": webview.report_title([attack] * 3, attack),
        "real title": webview.report_title(headline(record, kin), SCRIPT),
        "problem": webview.problem_title(attack),
        "questions": webview.questions(findings, kin["table"]),
        **{group: webview.findings_list(findings, group) for group in ("Severity", "Page", "Sample")},
    }
    for name, html in pieces.items():
        page = Page(html)
        assert SCRIPT in page.text, name  # the text is still shown, just harmless
        assert page.tags <= {"div", "section", "article", "header", "h1", "h2", "h3", "p", "ul", "ol", "li", "span",
                             "b", "i"}, name
        assert page.attributes <= {"class"}, name


def test_marked_up_record_shows_record_text_as_text(hostile):
    record, findings, _ = hostile
    # it starts like the right number, which is the only text that is also written by hand
    attack = f"1.5'\"><img src=x onerror=alert(1)><a href='javascript:x'>{SCRIPT}"
    findings = findings.astype({"recorded": str, "expected": str})
    findings[["recorded", "expected", "message"]] = attack
    text = ""
    for number in markup.form_pages(record):
        html = markup.record_page(record, findings, number)
        page = Page(html)
        assert page.tags <= {"div", "section", "header", "h2", "h3", "p", "ol", "li", "span", "b", "mark", "sup", "img",
                             "table", "thead", "tbody", "tr", "th", "td"}
        assert page.attributes <= {"class", "scope", "colspan", "rowspan", "tabindex", "role", "aria-label", "src",
                                   "alt"}
        for picture in re.findall("<img.*?>", html):  # the handwriting, nothing else
            assert re.fullmatch(r"<img src='data:image/svg\+xml;base64,[\w+/=]+' alt='should be 1\.5[^'<>]*'>",
                                picture)
        text += page.text
    assert text.count(attack) >= 2 * len(findings)  # the text is still shown, just harmless
    assert FORMULA in text and "<img" in markup.record_page(record, findings, 4)


def test_on_screen_charts_hold_no_text_from_the_record(hostile):
    for name in ("growth", "ln_od", "ph", "pellet"):
        chart = getattr(live_charts, name)(hostile[2]).to_json()
        assert "script" not in chart and "HYPERLINK" not in chart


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
