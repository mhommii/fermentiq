"""The marked-up record: it shows every entry as it was read, and a mark and a note for every finding."""

import re
from base64 import b64decode
from html import unescape

import pytest

from edited_record import edited_record
from fermentiq import markup
from fermentiq.checks import form_tables, run_checks, used
from fermentiq.html_report import ISSUE_NAMES
from test_growth_that_holds_up import CASES

UNUSUAL = CASES | {
    "a sample left out everywhere": [(table, 4, "*", "") for table in ("process", "pellets", "od")],
    "two OD600 rows missing": [("od", (5, 6), "*", "")],
    "unclear entries": [("process", 2, "temp_c", "3 7.0"), ("process", 3, "rpm", "250/300"), ("od", 5, "date", ""),
                        ("od", 2, "a_raw_1", "0.35 or 0.36"), ("pellets", 4, "tube_g", "1.5O21"),
                        ("pellets", 5, "gram_observations", ""), ("process", 6, "time_point", "about four")],
    "wrong times": [("process", 4, "time_point", "T=180 min"), ("process", 7, "clock_time", "25:99")],
    "wrong corrected OD": [("od", 8, "a_corrected_1", "2.404")],
}


def text(html):
    """What a reader sees, without the numbers of the notes."""
    return " ".join(unescape(re.sub(r"<[^>]*>", "", re.sub(r"<sup>.*?</sup>", "", html))).split())


def cells(html):
    """(sample, field) -> the HTML of its cell. The initials are under the field with "initials of " before it."""
    found = {}
    columns = next(columns for name, columns in markup.FORM.values() if f"aria-label='{name}" in html)
    for entries, initials in re.findall(r"<tr class='entries.*?'>(.*?)</tr><tr class='initials.*?'>(.*?)</tr>", html):
        sample, *entries = re.findall(r"<t[hd].*?</t[hd]>", entries)
        sample = int(text(sample))
        found |= {(sample, field): cell for (field, *_), cell in zip(columns, entries, strict=True)}
        fields = [f"initials of {column[2]}" for column in columns if column[2]]
        found |= {(sample, field): cell
                  for field, cell in zip(fields, re.findall(r"<td.*?</td>", initials), strict=True)}
    return found


def pages_of(record, findings):
    return {page: markup.record_page(record, findings, page) for page in markup.form_pages(record)}


@pytest.fixture(scope="module")
def review():
    record = edited_record()
    findings = run_checks(record)
    return record, findings, pages_of(record, findings)


@pytest.mark.parametrize("name", ["sample", "unclear entries"])
def test_every_entry_is_shown_as_it_was_read(name):
    record = edited_record(*UNUSUAL[name])
    html = pages_of(record, run_checks(record))
    assert list(html) == [1, 3, 4, 5, 6, 7, 9, 10]  # 2 and 8 have empty boxes for notes
    shown = {(table, *place): cell for page in html.values() for place, cell in cells(page).items()
             for table, (title, _) in markup.FORM.items() if f"aria-label='{title}" in page}
    for table, rows in form_tables(record).items():
        assert {column for column in rows if column.startswith("raw_")} == {f"raw_{field}" for field, *_ in
                                                                            markup.FORM[table][1]}
        for _, row in used(rows).iterrows():
            for field, *_ in markup.FORM[table][1]:
                assert text(shown[table, row["sample"], field]) == " ".join(row[f"raw_{field}"].split())
    signed = record.signatures
    for _, row in signed[signed["sample"] <= 9].iterrows():
        initials = f"{row['operator']} / {row['verifier']}".replace(" ,", ",").strip()
        assert text(shown[row["table"], row["sample"], f"initials of {row['field']}"]) == initials


@pytest.mark.parametrize("name", UNUSUAL)
def test_every_finding_has_a_note_and_a_mark(name):
    record = edited_record(*UNUSUAL[name])
    findings = run_checks(record)
    noted = set()
    for page in pages_of(record, findings).values():
        sheet, notes = page.split("<div class='notes'>")
        notes = re.findall(r"<li class='note(\d+)'>(.*?)</li>", notes)
        numbers = {number for number, _ in notes}
        assert len(numbers) == len(notes)
        assert set(re.findall(r"\bmark(\d+)", sheet)) == numbers  # the places on the sheet
        assert set(re.findall(r"\d+", " ".join(re.findall(r"<sup>.*?</sup>", sheet)))) == numbers
        noted |= {text(note) for _, note in notes}
    for _, row in findings.iterrows():
        note = f"{ISSUE_NAMES[row['check']]}{row['recorded']} should be {row['expected']}"
        assert any(text(note) in shown for shown in noted), note


@pytest.mark.parametrize("page, sample, field, mark", [
    (4, 3, "pellet_g", "struck"), (6, 9, "pellet_g", "struck"),  # the right number is known
    (4, 2, "pellet_g", "ring"), (4, 2, "tube_pellet_g", "ring"),  # it has to be weighed again
    (4, 1, "tube_g", "under"), (4, 3, "tube_g", None),  # written with its unit
    (3, 9, "date", "under"), (3, 8, "date", None),  # 2/10/26
    (10, 8, "time_point", "under"), (10, 7, "time_point", None),  # without a unit
    (9, 1, "a_corrected_2", "ring"), (9, 2, "a_corrected_2", None),  # one is blank, the other N/A
    (1, 4, "initials of gas_slpm", "ring"), (1, 5, "initials of gas_slpm", None),
    (1, 4, "initials of date", "under"), (1, 3, "initials of date", None),  # PK isn't on the member list
])
def test_marks_stand_where_the_error_is(review, page, sample, field, mark):
    cell = cells(review[2][page])[sample, field]
    assert re.findall(r"<span class='(struck|ring|under)", cell) == ([mark] if mark else [])


def test_a_finding_about_several_samples_marks_only_the_wrong_ones():
    record = edited_record(("od", 8, "date", "2/10/26"))  # page 10. On page 3 it is the date of sample 9
    findings = run_checks(record)
    assert findings.loc[findings["check"] == "date_format", ["sample", "page"]].values.tolist() == [["8, 9", "3, 10"]]
    for page, wrong, right in ((3, 9, 8), (10, 8, 9)):
        found = cells(markup.record_page(record, findings, page))
        assert "class='under'" in found[wrong, "date"] and "class='under'" not in found[right, "date"]


def test_the_right_number_is_written_beside_the_wrong_one(review):
    cell = cells(review[2][4])[3, "pellet_g"]  # its unit is in the heading of the column
    assert "<span class='struck'>0.0174</span>" in cell and "alt='should be 0.0124 g'" in cell
    assert f"src='{markup.handwritten('0.0124')}'" in cell
    record = edited_record(("process", 4, "time_point", "T=180 min"))
    cell = cells(markup.record_page(record, run_checks(record), 1))[4, "time_point"]
    assert "alt='should be 144 min (from clock time)'" in cell
    assert f"src='{markup.handwritten('144 min')}'" in cell  # a time without a unit would be a finding itself


def test_a_column_and_the_header_can_be_marked(review):
    headings = re.findall(r"<th scope='col'.*?</th>", review[2][1])
    assert [text(heading) for heading in headings if "class='ring" in heading] == ["pH reading (probe)",
                                                                                   "pH measured (meter)"]
    assert re.search(r"Serial # <span class='ring'></span><sup>", review[2][1])
    assert "Serial #" not in review[2][3]  # the form asks for it once


def test_unused_rows_are_crossed_out_with_one_line(review):
    crossed = r"<th scope='row'>10</th>(<td[^>]*rowspan='3'[^>]*crossed.*?</td>)</tr><tr class='unused'>" \
              r"<th scope='row'>11</th></tr><tr class='unused'><th scope='row'>12</th></tr>"
    for page in (3, 7, 10):  # on page 7 the form has its own text in these cells
        assert text(re.search(crossed, review[2][page])[1]) == "left blank"


def test_a_line_never_goes_through_something_written():
    record = edited_record(("process", 11, "notes", "spare tube"))
    page = markup.record_page(record, run_checks(record), 3)
    assert text(cells(page)[11, "notes"]) == "spare tube"
    assert len(re.findall("rowspan='1'[^>]*crossed", page)) == 2  # samples 10 and 12


def test_missing_rows_get_one_loop():
    record = edited_record(*UNUSUAL["two OD600 rows missing"])
    page = markup.record_page(record, run_checks(record), 9)
    assert re.findall(r"<tr class='entries(.*?)'><th[^>]*>(\d)", page) == [
        ("", "1"), ("", "2"), ("", "3"), ("", "4"), (" loop start", "5"), (" loop end", "6")]


def test_the_page_with_the_worst_finding_opens_first(review):
    record, findings, _ = review
    assert markup.first_page(record, findings) == 4
    assert markup.first_page(record, findings[findings["check"] == "date_format"]) == 3
    assert markup.first_page(record, findings.iloc[:0]) == 1


@pytest.mark.parametrize("pages, on_them", [("4", [4]), ("4–6, 9", [4, 5, 6, 9]), ("1, 10", [1, 10]), ("", [])])
def test_pages_of_a_finding(pages, on_them):
    assert [page for page in range(1, 13) if markup.on_page(pages, page)] == on_them


def test_a_page_without_findings_says_so(review):
    record, findings, _ = review
    page = markup.record_page(record, findings[findings["check"] == "date_format"], 5)
    assert "Nothing to correct on this page." in page and "<sup>" not in page


def test_free_text_is_shown_too():
    record = edited_record()
    record.notes = [{"page": 2, "text": "Foam at 40 min\nadded antifoam"}, {"page": 4, "text": "New scale"}]
    findings = run_checks(record)
    assert markup.form_pages(record) == [1, 2, 3, 4, 5, 6, 7, 9, 10]
    page = markup.record_page(record, findings, 2)
    assert "Foam at 40 min\nadded antifoam" in page and "doesn't check it" in page and "<table" not in page
    page = markup.record_page(record, findings, 4)
    assert "New scale" in page and "10 findings on this page" in page


def test_two_tables_on_one_page_are_both_shown():
    record = edited_record()
    for rows in (record.pellets, record.signatures[record.signatures["table"] == "pellet"]):
        rows["page"] = 1
    record.signatures.loc[record.signatures["table"] == "pellet", ["page", "page_2"]] = [1, None]
    page = markup.record_page(record, run_checks(record), 1)
    assert page.count("<table>") == 2 and "<h2>Process table and Pellet and Gram stain table</h2>" in page
    assert "<span class='struck'>0.0174</span>" in page and "T=97" in page


def test_the_handwriting_holds_only_known_strokes():
    drawn = b64decode(markup.handwritten("1.5 <script>2").partition("base64,")[2]).decode()
    assert drawn.count("<path") == 6 and "script" not in drawn  # 1 . 5, a space, the i, 2
