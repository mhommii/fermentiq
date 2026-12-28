"""The PDF report: every finding is in it once, everything stands on the page and nothing covers anything else."""

import io
import re
import warnings
from functools import cache
from itertools import combinations

import pandas as pd
import pymupdf
import pytest
from PIL import Image

from edited_record import edited_record
from fermentiq import pdf_report
from fermentiq.about import AUTHOR, GITHUB_URL, LINKEDIN_URL, NAME
from fermentiq.checks import is_correction, run_checks
from fermentiq.guidance import ISSUE_NAMES, how_to_fix
from fermentiq.kinetics import analyze
from fermentiq.report import SEVERITY_LABELS, SIGN_HERE, pages, sample_short
from fermentiq.style import CHART_SIZE_IN_REPORT, THEMES
from test_growth_that_holds_up import CASES, review
from test_hostile_input import ODD_TEXT, SCRIPT, hostile

LEFT, RIGHT = 16 * 72 / 25.4, 194 * 72 / 25.4  # the margins, in points
QUOTED, SPARE = "STIXGeneral", "DejaVuSansBook"  # fonts: Fira Sans is for everything else
MORE_TEXT = {"many words": "a long word and " * 60, "tabs and lines": "one\ttwo\nthree\r\nfour", "only spaces": "   ",
             "in the spare font": "β→☂"}


def everywhere(text):
    """The sample with this text in the header, the notes, the signatures and some entries."""
    record = edited_record(("process", [1, 2], "temp_c", text), ("process", 3, "date", text), ("od", 4, "a_raw_1", text),
                           ("pellets", [5, 6], "streak", text), ("pellets", 7, "gram_observations", text))
    record.header.update(equipment=text, group_id=text, members=[text])
    record.notes = [{"page": 1, "text": text}]
    record.signatures.loc[:40, ["operator", "raw"]] = text
    return record, run_checks(record), analyze(record)


def build(*reviewed):
    """Build a report and open it. An empty picture stands in for the charts, which take most of the time."""
    picture = io.BytesIO()
    Image.new("RGB", [int(100 * side) for side in CHART_SIZE_IN_REPORT], "white").save(picture, "PNG")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pdf_report, "render_png", lambda *_, **__: picture.getvalue())
        return pymupdf.open(stream=pdf_report.build_pdf(*reviewed))


@cache
def report_of(name):
    return build(*review(name))


def rgb(color):
    return "#" + "".join(f"{round(channel * 255):02x}" for channel in color)


def words(text):
    return " ".join(text.split())


def text_of(pdf):
    """What it says, without the first and the last line of each page."""
    return words(" ".join(page.get_text(clip=(0, 45, page.rect.width, 795)) for page in pdf))


def lettering(page):
    """(text, box, font) of every piece of text. The box is as high as the letters."""
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                (x0, _, x1, _), base, size = span["bbox"], span["origin"][1], span["size"]
                if span["text"].strip():
                    yield span["text"], pymupdf.Rect(x0, base - 0.7 * size, x1, base + 0.2 * size), span["font"]


def pieces(page):
    """(what, box) of every picture and every piece of text."""
    return [*(("a picture", pymupdf.Rect(picture["bbox"])) for picture in page.get_image_info()),
            *((text, box) for text, box, _ in lettering(page))]


def long_run():
    """54 samples, each with a note, and more unknown initials than fit on one page."""
    record, findings, kin = review("sample")
    table = pd.concat([kin["table"].assign(sample=kin["table"]["sample"] + 9 * n) for n in range(6)], ignore_index=True)
    table["od_flag"] = "read near the limit without dilution, so the real value is probably higher"
    names = findings.iloc[[0]].assign(check="initials_unknown", recorded=", ".join(f"Q{n}" for n in range(1500)))
    return record, pd.concat([findings, names], ignore_index=True), {**kin, "table": table}


def test_a_long_run_continues_on_the_next_page():
    pdf = build(*long_run())
    shown = text_of(pdf)
    assert all(f" S{n} " in shown for n in range(1, 55)) and "Q0, Q1, Q2," in shown and shown.count("Q1499?") == 1
    table = [words(page.get_text()) for page in pdf if "Wet pellet (mg)" in page.get_text()]
    assert len(table) > 1 and all("Sample Time (min) OD600" in page for page in table)  # each part has the headings


@pytest.mark.parametrize("name", [*CASES, *ODD_TEXT, *MORE_TEXT, "attacks", "a long run"])
def test_everything_is_on_the_page_and_nothing_covers_anything(request, name):
    odd = {**ODD_TEXT, **MORE_TEXT}
    pdf = (report_of(name) if name in CASES else build(*long_run()) if name == "a long run" else
           build(*(everywhere(odd[name]) if name in odd else request.getfixturevalue("hostile"))))
    for page in pdf:
        found = list(pieces(page))
        for what, box in found:
            assert LEFT - 1 <= box.x0 and box.x1 <= RIGHT + 1 and 20 < box.y0 and box.y1 < 825, (page.number, what, box)
        for (one, a), (other, b) in combinations(found, 2):
            shared = a & b
            assert shared.width < 0.6 or shared.height < 0.6, (page.number, one, other)
        papers = [d["rect"] for d in page.get_drawings() if d["type"] == "f" and rgb(d["fill"]) == THEMES["classic"].paper]
        for what, box, font in lettering(page):  # a quote stands on its paper, which covers nothing else
            on_paper = any((paper & box).width > 0.6 and (paper & box).height > 0.6 for paper in papers)
            assert on_paper if font == QUOTED else not on_paper or font == SPARE, (page.number, what)


@pytest.mark.parametrize("name", CASES)
def test_every_finding_is_there_once_with_its_page_and_a_box_to_tick(name):
    pdf, findings = report_of(name), review(name)[1]
    shown = text_of(pdf)
    for _, row in findings.iterrows():
        between = "" if is_correction(row) else "should be "
        entry = words(f"{sample_short(row['sample'])} {pages(row['page'])} {row['recorded']} {between}{row['expected']}")
        assert entry in shown, entry
    for check, rows in findings.groupby("check"):
        assert shown.count(f"How to fix {how_to_fix(check)}") == 1  # said once, not once per sample
        reasons = rows["message"].map(words)
        for reason in reasons.unique():  # and so is the reason, unless the entries have different ones
            assert shown.count(reason) == (1 if reasons.nunique() == 1 else (reasons == reason).sum()), reason
    boxes = [d for page in pdf for d in page.get_drawings() if d["type"] == "s" and 7 < d["rect"].height < 8]
    assert len(boxes) == len(findings)
    counts = findings["severity"].value_counts()
    for key, label in SEVERITY_LABELS.items():
        assert bool(re.search(rf"{label} {counts.get(key, 0)} findings?: ", shown)) == bool(counts.get(key, 0))


@pytest.mark.parametrize("name", CASES)
def test_a_problem_stands_together_with_its_first_entry_and_its_fix(name):
    findings, on_page = review(name)[1], [words(page.get_text()) for page in report_of(name)]
    for (severity, check), rows in findings.groupby(["severity", "check"], sort=False, observed=True):
        first = words(f"{sample_short(rows['sample'].iloc[0])} {pages(rows['page'].iloc[0])} {rows['recorded'].iloc[0]}")
        issue = re.compile(rf"{re.escape(ISSUE_NAMES[check])} .*?{re.escape(how_to_fix(check))} {re.escape(first)}")
        page = next((text for text in on_page if issue.search(text)), None)
        assert page, (check, first)
        if check == findings.loc[findings["severity"] == severity, "check"].iloc[0]:  # and so does the heading above it
            assert re.search(rf"{SEVERITY_LABELS[severity]} \d+ findings?: .*?{re.escape(ISSUE_NAMES[check])}", page)


def test_the_sample_fits_on_five_pages_and_starts_with_the_result():
    pdf = report_of("sample")
    assert len(pdf) == 5
    first = words(pdf[0].get_text())
    assert first.index("Needs review") < first.index("Critical 4 findings: a recorded number is wrong")
    assert "S3 page 4 0.0174 g 0.0124 g" in first and "0.80 h⁻¹" in first and "1.41" in first


def test_a_character_that_no_font_has_shows_as_a_box_and_harms_nothing():
    record, findings, kin = everywhere("🧫 細 ☂")  # the umbrella is in the spare font: fpdf2 loses its place after one
    pdf = build(record, findings, kin)
    assert words(pdf[0].get_text()).startswith("FermentIQ Batch record review □ □ ☂, 02 Oct 2026 E. coli in a □ □ ☂, 9")
    shown = text_of(pdf)
    assert "page 1 □ □ ☂ should be the temperature" in shown
    for sentence in (*findings["message"], *map(how_to_fix, findings["check"])):  # nothing after it is garbled
        assert words(sentence.replace("🧫 細", "□ □")) in shown


def test_text_that_looks_like_a_code_of_the_program_stays_as_it_is():
    pdf = build(*everywhere("{nb} **b** __i__ <b>x</b>"))
    assert "{nb} **b** __i__ <b>x</b>, 02 Oct 2026" in words(pdf[0].get_text())


def test_attacks_are_shown_as_text(hostile):
    pdf = build(*hostile)
    assert SCRIPT in text_of(pdf)
    assert {link["uri"] for page in pdf for link in page.get_links()} == {GITHUB_URL, LINKEDIN_URL}
    assert all(link["kind"] == pymupdf.LINK_URI for page in pdf for link in page.get_links())
    assert not re.search(rb"/(JavaScript|JS|Launch|SubmitForm|AA|EmbeddedFile)\b", pdf.tobytes(expand=255))
    assert pdf.xref_get_key(pdf.pdf_catalog(), "OpenAction")[0] == "array"  # it opens on the first page, that is all


def test_every_page_has_its_number_also_in_a_long_report(hostile):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        pdf = build(*hostile)
    assert len(pdf) > 9
    for number, page in enumerate(pdf, 1):
        text, box = list(pieces(page))[-1]
        assert text == f"Page {number} of {len(pdf)}" and abs(box.x1 - RIGHT) < 1
        assert f"{NAME} by {AUTHOR}, github.com/mhommii" in words(page.get_text())


@pytest.mark.parametrize("look", THEMES)
def test_the_end_has_lines_to_sign_and_the_bookmarks_lead_to_each_part(look):
    pdf = build(*review("sample"), look)
    last = words(pdf[-1].get_text())
    assert all(line in last for line in SIGN_HERE)
    assert f"project by {AUTHOR}: github.com/mhommii and linkedin.com/in/" in last
    assert f"Look of this report: {THEMES[look].label}." in last
    for _, title, page in pdf.get_toc():
        assert title in words(pdf[page - 1].get_text())
    assert [title for _, title, _ in pdf.get_toc()] == [
        "Critical", "Major", "Minor", "Questions to settle with the team", "What the run shows", "Sample data"]
    assert pdf.metadata["title"] == "Batch record review: Group A, 02 Oct 2026" and pdf.metadata["author"] == NAME
    assert pdf.xref_get_key(pdf.pdf_catalog(), "Lang") == ("string", "en")


def test_with_nothing_to_correct_there_is_no_empty_section():
    record, findings, kin = review("sample")
    pdf = build(record, findings[:0], kin)
    assert [title for _, title, _ in pdf.get_toc()] == ["Questions to settle with the team", "What the run shows",
                                                        "Sample data"]
    assert "Pass No findings. Every check passed." in text_of(pdf) and "How to fix" not in text_of(pdf)
    calm = kin | {"table": kin["table"].assign(ph_probe=7.0)}
    assert "team None. No open questions. What the run shows" in text_of(build(record, findings[:0], calm))
