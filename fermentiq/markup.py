"""The record with its findings marked on it: one sheet per page of the form, the way a reviewer marks a copy.

A sheet shows what FermentIQ read in the PDF, so a visitor can also see whether it was read correctly. In blue pen:
  * a wrong number is struck through, with the right one (worked out in checks.py) written beside it
  * other critical and major findings are circled, minor ones underlined
  * a row that is missing has a loop around it, and unused rows are crossed out with one line
  * a small number leads to the note beside the sheet
Text from the PDF goes through webview.e (html.escape). The handwriting is drawn from digits and "min" only.
"""

import re
from base64 import b64encode

from .checks import DATE_FORMAT, form_tables, is_correction, lacks_unit, run_samples
from .guidance import ISSUE_NAMES
from .hero import PEN
from .report import SEVERITY_LABELS
from .webview import e, mark, recorded_and_expected

# table -> its name, and its columns: (field, heading on the form, what its initials are stored under, columns the
# initials span). No initials: None when the column before it has them for both, "" when the form asks for none.
FORM = {
    "process": ("Process table", [
        ("date", "Date", "date", 1), ("time_point", "Time point", "time_point", 1),
        ("clock_time", "Clock time", "clock_time", 1), ("rpm", "Agitation (RPM)", "rpm", 1),
        ("temp_c", "Temperature (°C)", "temp_c", 1), ("ph_probe", "pH reading (probe)", "ph_probe", 1),
        ("ph_meter", "pH measured (meter)", "ph_meter", 1), ("gas_slpm", "Gas flow (SLPM)", "gas_slpm", 1),
        ("notes", "Notes", "notes", 1)]),
    "pellet": ("Pellet and Gram stain table", [
        ("tube_g", "Tube weight (g)", "tube_g", 1), ("tube_pellet_g", "Tube with pellet (g)", "tube_pellet_g", 1),
        ("pellet_g", "Calculated pellet (g)", "pellet_g", 1), ("streak", "Quadrant streak", "streak", 1),
        ("gram_performed", "Gram stain (Y\u00a0/\u00a0N)", "gram_performed", 1),
        ("gram_observations", "Gram stain observations", "gram_observations", 1),
        ("comments", "Comments", "comments", 1)]),
    "od": ("OD600 table", [
        ("date", "Date", "date", 1), ("time_point", "Time point", "time_point", 1),
        ("a_raw_1", "Absorbance #1", "a_raw", 2), ("a_raw_2", "Absorbance #2", None, 0),
        ("df_1", "Dilution factor #1", "df", 2), ("df_2", "Dilution factor #2", None, 0),
        ("a_corrected_1", "Corrected #1", "a_corrected", 2), ("a_corrected_2", "Corrected #2", None, 0),
        ("notes", "Notes", "", 1)]),
}
# findings about two columns, and the cells that some findings are about when they name several samples
TWO_COLUMNS = {"od notes / corrected #2": "notes, a_corrected_2", "ph_probe vs ph_meter": "ph_probe, ph_meter"}
CONCERNS = {"date_format": lambda row, field: not re.match(DATE_FORMAT, row["raw_date"]),
            "time_units": lambda row, field: lacks_unit(row),
            "blank_cells": lambda row, field: not row[f"raw_{field}"]}
PRINTED = re.compile(r"\*OperatorandVerifiermustputinitials|N/A|Y/N", re.IGNORECASE)  # on the form from the start
SERIAL = "", "serial", 0, ""  # the place of the serial number, above the first table
SHORT = 14  # an entry of up to this many characters stays on one line
# the pen also writes the unit of a time, because the form asks for it in the entry
LETTERS = PEN | {" ": "", "i": "M1.9 8.6C1.7 10.6 1.6 12.6 1.6 14.6M2.2 5.4l.3.5",
                 "m": "M1.2 8.6c.2 2 .1 4 0 6 .2-2.6 1.2-5.4 2.6-5.6 1.6-.1 1 3.4.8 5.4.4-2.6 1.4-5.2 2.8-5.4"
                      " 1.8-.1 1 3.6 1.2 5.4",
                 "n": "M1.2 8.6c.2 2 .1 4 0 6 .3-2.8 1.6-5.4 3.2-5.6 2-.1 1.2 3.4 1.4 5.4"}
WIDTHS = {".": 4, " ": 4, "i": 4, "n": 8}


def form_pages(record):
    """The pages of the form with something on them: a table or a note."""
    written = {int(page) for rows in form_tables(record).values() for page in rows["page"]}
    return sorted(written | {int(note["page"]) for note in record.notes})


def on_page(text, page):
    """Is this page one of '1, 4–6, 9'?"""
    spans = [[int(n) for n in re.findall(r"\d+", part)] for part in str(text).split(",")]
    return any(span and span[0] <= page <= span[-1] for span in spans)


def first_page(record, findings):
    """The page to open first: the one with the most severe finding."""
    pages = form_pages(record)
    return next((page for text in findings["page"] for page in pages if on_page(text, page)), pages[0])


def places(finding, record, table, rows):
    """Where a finding belongs among these rows: (table, part of it, sample, field) of every cell it is about."""
    check, field, everyone = finding["check"], str(finding["field"]), str(finding["sample"]) == "all"
    named = run_samples(record) if everyone else {int(n) for n in re.findall(r"\d+", str(finding["sample"]))}
    rows = rows[rows["sample"].isin(named)]
    samples = [int(sample) for sample in rows["sample"]]
    if field.endswith(" table"):  # whole rows
        return [(table, "row", sample, "") for sample in samples if field == f"{table} table"]
    if check == "initials_unknown":
        signed = record.signatures[(record.signatures["table"] == table) & record.signatures["sample"].isin(samples)]
        return [(table, "initials", int(row["sample"]), row["field"]) for _, row in signed.iterrows()
                if finding["recorded"] in re.split(r"[,\s]+", f"{row['operator']} {row['verifier']}".replace(".", ""))]
    if check in ("initials_missing", "self_verified"):  # the field reads "process.gas_slpm"
        signed_table, name = field.split(".", 1)
        return [(table, "initials", sample, name) for sample in samples if table == signed_table]
    fields = [name for name, *_ in FORM[table][1]]
    fields = [name for name in TWO_COLUMNS.get(field, field).split(", ") if name in fields]
    if everyone:
        return [(table, "heading", 0, name) for name in fields]
    concerned = CONCERNS.get(check, lambda row, field: True)
    return [(table, "entry", int(row["sample"]), name) for _, row in rows.iterrows() for name in fields
            if concerned(row, name)]


def handwritten(value):
    """A number as pen strokes, for an <img>: st.html takes out inline SVG."""
    strokes, left = [], 0
    for char in value:
        if char in LETTERS:
            strokes.append(f"<path d='{LETTERS[char]}' transform='translate({left} 0)'/>")
            left += WIDTHS.get(char, 10)
    svg = (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='-1 -1 {left + 2} 18' width='{left + 2}' height='18'>"
           "<g fill='none' stroke='#2456d6' stroke-width='1.5' stroke-linecap='round' stroke-linejoin='round'>"
           f"{''.join(strokes)}</g></svg>")
    return f"data:image/svg+xml;base64,{b64encode(svg.encode()).decode()}"


class Pen:
    """The marks on one page."""

    def __init__(self):
        self.marks = {}  # place -> [(number of the note, finding)]
        self.written = set()

    def numbers(self, place):
        """The numbers of the notes that belong here. The same initials in a whole row get theirs only once."""
        numbers = [number for number, _ in self.marks.get(place, [])]
        if place[1] == "initials":
            numbers = [number for number in numbers if (number, place[:3]) not in self.written]
            self.written.update((number, place[:3]) for number in numbers)
        return f"<sup><span class='fq-sr'>note </span>{', '.join(map(str, numbers))}</sup>" if numbers else ""

    def around(self, place, text, shown=""):
        """The text of a cell with its marks. shown: the text as HTML, if it is more than plain text."""
        found = [finding for _, finding in self.marks.get(place, [])]
        text = re.sub("[ \t\r\n]+", " ", str(text)).strip()
        shown = shown or e(text if len(text) > SHORT or place[1] == "heading" else text.replace(" ", "\u00a0"))
        if not found:
            return shown
        right = next((str(finding["expected"]) for finding in found if is_correction(finding)), None)
        if right:
            number = re.match(r"[\d.]+( min)?", right)[0]  # other units are in the heading of the column
            marked = (f"<span class='struck'>{shown}</span>"
                      f"<img src='{handwritten(number)}' alt='should be {e(right)}'>")
        elif text and all(finding["severity"] == "minor" for finding in found):
            marked = f"<span class='under'>{shown}</span>"
        else:  # an oval would cut through a text of several lines
            several = len(text) > SHORT or place[1] == "heading"
            marked = f"<span class='ring{' long' * several}'>{shown}</span>"
        return marked + self.numbers(place)

    def cell(self, tag, place, content, attributes="", names=()):
        """A cell with this content (HTML). Its class names tie it to its notes: pointing at one lights up the other."""
        names = " ".join([*names, *(f"mark{number}" for number, _ in self.marks.get(place, []))])
        named = f" class='{names}'" if names else ""
        return f"<{tag}{attributes}{named}>{content}</{tag}>"


def _letters(chosen):
    """The form's own 'Y / N', with the highlighted letter."""
    return "\u00a0/\u00a0".join(f"<mark>{letter}</mark>" if letter == chosen else letter for letter in "YN")


def _rows(record, table, rows, pen):
    """The body of a table: two lines for every sample, with the entries and with their initials."""
    columns = FORM[table][1]
    signed = record.signatures
    signed = signed[signed["table"] == table] if "table" in signed else signed  # empty when no initials were read
    initials = {(row["sample"], row["field"]): f"{row['operator']} / {row['verifier']}".replace(" ,", ",")
                for _, row in signed.iterrows()}

    whole = {sample: pen.marks[table, "row", sample, ""][0][1]["check"] for sample in rows["sample"]
             if (table, "row", sample, "") in pen.marks}
    crossed = {row["sample"] for _, row in rows.iterrows() if whole.get(row["sample"]) == "unused_rows"
               and not PRINTED.sub("", re.sub(r"\s", "", "".join(row.filter(regex="^raw_"))))}

    lines = []
    for _, row in rows.iterrows():
        sample = int(row["sample"])
        place = table, "row", sample, ""
        if sample in crossed:  # one line through all the unused rows under each other
            run = 0
            while sample + run in crossed:
                run += 1
            block = "" if sample - 1 in crossed else pen.cell(
                "td", place, f"<span class='fq-sr'>left blank</span>{pen.numbers(place)}",
                f" colspan='{len(columns)}' rowspan='{run}'", ["crossed"])
            lines.append(f"<tr class='unused'><th scope='row'>{sample}</th>{block}</tr>")
            continue
        top, bottom = [], []
        for field, _, initials_of, span in columns:
            here = table, "entry", sample, field
            letters = _letters(row[field]) if field == "gram_performed" and row[field] in ("Y", "N") else ""
            top.append(pen.cell("td", here, pen.around(here, row.get(f"raw_{field}", ""), letters),
                                " rowspan='2'" * (initials_of == "")))
            if initials_of:
                here = table, "initials", sample, initials_of
                bottom.append(pen.cell("td", here, pen.around(here, initials.get((sample, initials_of), "")),
                                       f" colspan='{span}'" * (span > 1)))
        loop = ""
        if sample in whole:  # one loop around all the missing rows under each other
            loop = " loop" + " start" * (sample - 1 not in whole) + " end" * (sample + 1 not in whole)
        number = pen.numbers(place) if "start" in loop else ""
        head = pen.cell("th", place, f"{sample}{number}", " scope='row' rowspan='2'")
        lines.append(f"<tr class='entries{loop}'>{head}{''.join(top)}</tr>"
                     f"<tr class='initials{loop}'>{''.join(bottom)}</tr>")
    return "".join(lines)


def _table(record, table, rows, page, pen):
    name, columns = FORM[table]
    heads = ""
    for field, label, *_ in columns:
        here = table, "heading", 0, field
        wide = ["wide"] * (field == "gram_observations")
        heads += pen.cell("th", here, pen.around(here, label), " scope='col'", wide)
    return (f"<div class='fq-scroll' tabindex='0' role='region' aria-label='{name}, page {page}'><table>"
            f"<thead><tr><th scope='col'>Sample</th>{heads}</tr></thead>"
            f"<tbody>{_rows(record, table, rows, pen)}</tbody></table></div>"
            "<p class='small'>Under each entry: initials of the operator / verifier</p>")


def record_page(record, findings, page):
    """One page of the form as a marked-up sheet, and a numbered note for every finding on it."""
    header, first, pen, noted, tables = record.header, page == form_pages(record)[0], Pen(), [], {}
    for table, rows in form_tables(record).items():
        if (rows["page"] == page).any():
            tables[table] = rows[rows["page"] == page]
    for _, finding in findings.iterrows():
        if finding["check"] == "serial_blank":
            found = [SERIAL] * first
        else:
            found = [place for table, rows in tables.items() if on_page(finding["page"], page)
                     for place in places(finding, record, table, rows)]
        if found:
            noted.append(finding)
        for place in found:
            pen.marks.setdefault(place, []).append((len(noted), finding))

    sheet = ""
    if first:
        serial = pen.cell("p", SERIAL, f"Serial # {pen.around(SERIAL, header.get('serial_number', ''))}")
        sheet += (f"<div class='top'>{serial}<p>Group ID: <b>{e(header.get('group_id', ''))}</b></p>"
                  f"<p>Group members: <b>{e(', '.join(header.get('members', [])))}</b></p></div>")
    sheet += "".join(_table(record, table, rows, page, pen) for table, rows in tables.items())
    sheet += "".join(f"<p class='free'>Notes: <b>{e(note['text'])}</b></p>"
                     for note in record.notes if note["page"] == page)

    notes = "".join(
        f"<li class='note{number}'><span class='number'>{number}</span><div><h3>{mark(finding['severity'])}"
        f"<span class='fq-sr'>{SEVERITY_LABELS[finding['severity']]}: </span>"
        f"{e(ISSUE_NAMES.get(finding['check'], finding['check']))}</h3>"
        f"<p>{recorded_and_expected(finding)}</p></div></li>" for number, finding in enumerate(noted, start=1))
    if noted:
        count = f"{len(noted)} finding{'s' * (len(noted) != 1)} on this page"
    else:
        count = "Nothing to correct on this page." if tables else "FermentIQ shows free text, but doesn't check it."
    title = " and ".join(FORM[table][0] for table in tables) or "Notes"
    name = " in ".join(filter(None, (f"{header.get('organism', '')} GROWTH", header.get("equipment", ""))))
    return (f"<section class='fq fq-markup'><div class='sheet'><header><span>BATCH RECORD for {e(name)}</span>"
            f"<span>Page {page}</span></header>{sheet}</div>"
            f"<div class='notes'><h2>{title}</h2><p class='fq-key'>{count}</p><ol>{notes}</ol></div></section>")


LINKED = range(1, 41)  # more findings than this on one page have no link between the note and the mark
STYLE = """<style>
/* the record with the findings marked on it: first the choice of the page, on one line with what the tab shows */
.st-key-sheet_page { align-items: center; gap: .4rem 1.75rem; }
.st-key-sheet_page [data-testid="stButtonGroup"] { display: flex; flex-flow: row wrap; align-items: center;
  gap: .25rem .75rem; }
.st-key-sheet_page label { margin: 0; }
.st-key-sheet_page .fq-key { margin: 0 !important; }
.fq-markup { display: grid; grid-template-columns: minmax(0, 1fr) 19rem; gap: 1.5rem 2rem; align-items: start; }
.fq-markup .sheet { background: var(--fq-paper); color: var(--fq-paper-ink); border-radius: 3px;
  padding: 0 .8rem .8rem; }
.fq-markup .sheet > header { display: flex; justify-content: space-between; gap: 1rem; padding: .75rem 0 .6rem;
  font-size: .875rem; font-weight: 700; }
.fq-markup .sheet > header span + span { font-weight: 400; white-space: nowrap; }
.fq-markup .top { display: flex; flex-wrap: wrap; gap: .2rem 2rem; font-size: .9375rem; }
.fq-markup .top p { padding-bottom: .75rem; }
.fq-markup .sheet b { font: 1.0625rem/1.25 "Times New Roman", "Liberation Serif", Tinos, serif; white-space: pre-line; }
.fq-markup .free { border-top: 1px solid #b4b8b8; margin-top: .6rem; padding-top: .6rem; font-size: .9375rem; }
.fq-markup .small { font-size: .8125rem; color: #4a5463; padding-top: .5rem; }

/* on a narrow screen the table keeps the width it has beside the notes, and can be moved */
.fq-markup table { font: 1.0625rem/1.25 "Times New Roman", "Liberation Serif", Tinos, serif; min-width: 50.8rem; }
.fq-markup th, .fq-markup td, .fq-markup td:last-child, .fq-markup th:last-child { width: auto; padding: .5rem .3rem;
  border: 1px solid #39424e; color: var(--fq-paper-ink); text-align: center; vertical-align: middle;
  white-space: normal; }
.fq-markup th { background: #e2e1dc; font: 500 .8125rem/1.25 FiraSans, sans-serif; }
.fq-markup .wide { min-width: 10.75rem; }
.fq-markup .entries td:not([rowspan]) { border-bottom-color: #b4b8b8; }
.fq-markup .initials td, .fq-markup .initials td:last-child { font: .8125rem/1.3 FiraSans, sans-serif; color: #4a5463;
  border-top-color: #b4b8b8; padding: .15rem .25rem .2rem; }
.fq-markup mark { background: #ffe94d; color: inherit; padding: 0 .15em; }

/* the blue pen */
.fq-markup .struck { text-decoration: line-through 1.6px var(--fq-pen); }
.fq-markup img { display: inline; height: 1.2rem; max-width: none; margin-left: .4rem; vertical-align: -.2rem;
  transform: rotate(-3deg); }
.fq-markup .ring { display: inline-block; min-width: 2.4rem; min-height: 1.35rem; padding: .05rem .5rem .1rem;
  border: 1.6px solid var(--fq-pen); border-radius: 48% 52% 46% 54% / 58% 50% 50% 42%; }
.fq-markup .ring:empty { vertical-align: -.35rem; }
.fq-markup .long { border-radius: 1.5rem 1.8rem 1.4rem 1.9rem / 1.4rem 1.6rem 1.8rem 1.5rem;
  padding: .3rem .6rem .35rem; }
.fq-markup th .long { padding-inline: .3rem; }
.fq-markup .under { border-bottom: 1.6px solid var(--fq-pen); padding-bottom: .05rem; }
.fq-markup .crossed { background: no-repeat linear-gradient(to top right, transparent calc(50% - 1.1px),
  var(--fq-pen) calc(50% - .5px), var(--fq-pen) calc(50% + .5px), transparent calc(50% + 1.1px)); }
.fq-markup .unused th, .fq-markup .entries td { height: 2.3rem; }
/* the loop: every cell draws its own part. In the last column that is one cell, or the entry and the initials */
.fq-markup .loop > td { box-shadow: inset 0 var(--above, 0) var(--fq-pen), inset 0 var(--below, 0) var(--fq-pen),
  inset var(--before, 0) 0 var(--fq-pen), inset var(--after, 0) 0 var(--fq-pen); }
.fq-markup .entries.loop > th + td, .fq-markup .initials.loop > :first-child { --before: 2px; }
.fq-markup .entries.loop > :last-child,
  .fq-markup .entries.loop:not(:has(> td[rowspan])) + tr > :last-child { --after: -2px; }
.fq-markup .entries.start > td { --above: 2px; }
.fq-markup .initials.end > td, .fq-markup .entries.end > td[rowspan] { --below: -2px; }

/* the sample's number stays while the table is moved */
.fq-markup th[scope="row"], .fq-markup thead th:first-child { position: sticky; left: 0; z-index: 1;
  box-shadow: inset -1px 0 #39424e; }

/* a note's number stands in the corner of the cell, so it never moves the entry */
.fq-markup sup { color: var(--fq-pen); font: 500 .75rem/1 FiraSans, sans-serif; white-space: nowrap;
  vertical-align: super; margin-left: .2rem; }
.fq-markup thead th + th, .fq-markup tr:not(.initials) td { position: relative; }
.fq-markup th > sup, .fq-markup tr:not(.initials) td > sup { position: absolute; top: .3rem; right: .3rem; margin: 0; }
.fq-markup th:has(> sup), .fq-markup tr:not(.initials) td:has(> sup) { padding-inline: .6rem; }
.fq-markup td:has(> .struck) { padding-top: 1rem; }  /* the right number is under the wrong one: more room above */
.fq-markup .initials td:has(> sup) { white-space: nowrap; }

.fq-markup ol { list-style: none; margin-top: .75rem; }
.fq-markup .notes li { display: grid; grid-template-columns: 1.5rem minmax(0, 1fr); margin: 0; font-size: 1rem;
  border-top: 1px solid var(--fq-line); padding: .6rem 0 .65rem; }
.fq-markup .number { color: #8fb0ff; font-weight: 500; }
.fq-markup h3 { font-size: 1rem; line-height: 1.5; }
.fq-markup h3 .fq-mark { margin-right: .5rem; }
MARKS { background-color: #dbe4fa; }
NOTES { background-color: #15223c; }

/* the sheet stays beside its notes, where the screen is high enough to show all of it */
@media (min-width: 1241px) and (min-height: 800px) { .fq-markup .sheet { position: sticky; top: 7.25rem; } }
@media (max-width: 1240px) { .fq-markup { grid-template-columns: minmax(0, 1fr); } }
@media print {
  .st-key-sheet_page [data-testid="stButtonGroup"] { display: none; }
  .fq-markup { grid-template-columns: minmax(0, 1fr); }
  .fq-markup .sheet { position: static; zoom: .84; print-color-adjust: exact; -webkit-print-color-adjust: exact; }
  .fq-markup .notes li { break-inside: avoid; }
  .fq-markup .number { color: var(--fq-pen); }
}
</style>""".replace("MARKS", ", ".join(f".fq-markup:has(.note{n}:hover) .mark{n}" for n in LINKED)
                    ).replace("NOTES", ", ".join(f".fq-markup:has(.mark{n}:hover) .note{n}" for n in LINKED))
