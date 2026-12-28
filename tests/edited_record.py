"""The public sample with other entries in some of its cells, for tests of incomplete and unusual records."""

import re
from copy import deepcopy
from functools import cache
from pathlib import Path

import pdfplumber
import pymupdf

from fermentiq.parse_record import (OD_COLUMNS, PELLET_COLUMNS, PROCESS_COLUMNS, clean, find_columns,
                                    is_signature_row, parse_record, read_values)

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "sample_batch_record.pdf"
ALL_SAMPLES = range(1, 13)
FIELDS = {"process": list(PROCESS_COLUMNS), "pellets": list(PELLET_COLUMNS),
          "od": ["date", "time_point", "notes", *(f"{name}_{n}" for name in ("a_raw", "df", "a_corrected") for n in (1, 2))]}


@cache
def _sample():
    return parse_record(SAMPLE)


def edited_record(*changes, chosen=None):
    """Changes are (table, sample or samples, field, new text); the field "*" is the whole row.

    chosen: the Gram stain Y or N that is highlighted, for some samples: {3: "N"}.
    """
    record = deepcopy(_sample())
    for table, samples, field, text in changes:
        rows = getattr(record, table)
        here = rows["sample"].isin([samples] if isinstance(samples, int) else samples)
        for name in FIELDS[table] if field == "*" else [field]:
            rows.loc[here, f"raw_{name}"] = text
    for sample, choice in (chosen or {}).items():
        record.pellets.loc[record.pellets["sample"] == sample, "gram_performed"] = choice
    return read_values(record)


def with_od600(*values):
    """The changes that give the samples these OD600 readings, for as many samples as there are values.

    A value of 1.0 or more is entered as a diluted sample, the way the form asks for it.
    """
    changes = [("od", range(len(values) + 1, 13), "*", "")]
    for sample, value in enumerate(values, 1):
        dilution, calculation = (2, f"{value / 2:.4f} x 2 = {value:.3f}") if value >= 1 else (1, "N/A")
        cells = {"a_raw_1": f"{min(value, 1.05):.3f}", "df_1": str(dilution), "notes": calculation,
                 "a_corrected_1": f"{value:.3f}" if value >= 1 else "N/A"}
        changes += [("od", sample, field, text) for field, text in cells.items()]
    return changes


@cache
def _cells():
    """(table, sample, field) -> (page index, box) for every entry on the form. Headings: ("heading", page, field)."""
    boxes, count = {}, {"process": 0, "od": 0}
    with pdfplumber.open(SAMPLE) as pdf:
        for index, page in enumerate(pdf.pages):
            tables = page.find_tables()
            if not tables:
                continue
            table = max(tables, key=lambda t: len(t.rows))
            texts = table.extract()
            header = " ".join(map(clean, texts[0]))
            kind, columns = next(((kind, columns) for word, kind, columns in (
                ("Clock Time", "process", PROCESS_COLUMNS), ("Microcentrifuge", "pellets", PELLET_COLUMNS),
                ("Absorbance", "od", OD_COLUMNS)) if word in header), (None, None))
            if kind is None:
                continue
            columns = find_columns(texts[0], columns)
            boxes |= {("heading", index + 1, name): (index, table.rows[0].cells[at]) for name, at in columns.items()}
            for row, shape in zip(texts[1:], table.rows[1:]):
                if is_signature_row(row) or (kind == "pellets" and not clean(row[0]).isdigit()) or (
                        kind != "pellets" and row[columns["date"]] is None):
                    continue
                if kind == "pellets":
                    sample = int(clean(row[0]))
                else:
                    count[kind] += 1
                    sample = count[kind]
                for name, at in columns.items():
                    if kind == "od" and name in ("a_raw", "df", "a_corrected"):
                        boxes |= {(kind, sample, f"{name}_{n}"): (index, shape.cells[at + n - 1]) for n in (1, 2)}
                    else:
                        boxes[kind, sample, name] = index, shape.cells[at]
    return boxes


def edited_pdf(*changes, without_pages=()):
    """The same changes made in the PDF itself: the old text is taken out of the cell and the new text put in.

    ("heading", page, field, text) changes the heading of a column.
    """
    pdf = pymupdf.open(SAMPLE)
    texts = {}
    for table, samples, field, text in changes:
        for sample in [samples] if isinstance(samples, int) else samples:
            for name in FIELDS[table] if field == "*" else [field]:
                texts[table, sample, name] = text
    places = []
    for cell, text in texts.items():
        index, (x0, top, x1, bottom) = _cells()[cell]
        places.append((index, pymupdf.Rect(x0 + 1, top + 1, x1 - 1, bottom - 1), cell, text))
        pdf[index].add_redact_annot(places[-1][1], fill=False)
    for page in pdf:
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    for index, box, (table, _, field), text in places:
        replicate = re.search(r"_([12])$", field) if table == "od" else None  # the form prints "Sample #1" in these
        text = f"Sample #{replicate[1]}\n{text}" if replicate else text
        if text:
            pdf[index].insert_textbox(box, text, fontsize=7, fontname="helv")
    if without_pages:
        pdf.delete_pages([page - 1 for page in without_pages])
    return pdf.tobytes()
