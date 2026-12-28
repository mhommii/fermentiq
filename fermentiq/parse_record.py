"""Read a BioFlo 120 batch-record PDF into structured tables.

The batch record has three kinds of tables:
  * process table   (pages 1, 3): time, clock, RPM, temperature, pH, gas flow
  * pellet table    (pages 4-8):  tube weights, pellet weight, streak, Gram stain
  * OD table        (pages 9-10): absorbance at 600 nm, dilution factor
Every sample takes two rows in a table: one with the values, and one
underneath with the operator/verifier initials for each value.

We keep the RAW text of every cell next to the parsed number, because the
documentation checks need to see exactly what was written (e.g. "1.5267g").
A cell that doesn't clearly hold one number becomes NaN, never a guess: the
checks report it, and no result uses it.
"""

import re
from dataclasses import dataclass, field
from functools import partial
from math import inf, isnan

import pandas as pd
import pdfplumber

# Column keyword -> our field name. A column is found by searching its header text.
PROCESS_COLUMNS = {
    "date": "Date",
    "time_point": "Time Point",
    "clock_time": "Clock Time",
    "rpm": "Agitation",
    "temp_c": "Temperature",
    "ph_probe": "pH Reading",
    "ph_meter": "pH Measured",
    "gas_slpm": "Gas Flow",
    "notes": "Notes",
}
PELLET_COLUMNS = {
    "tube_g": "Tube Weight",
    "tube_pellet_g": "Tube with Pellet",
    "pellet_g": "Calculated Pellet",
    "streak": "Quadrant Streak",
    "gram_observations": "Observations",
    "comments": "Comments",
}
OD_COLUMNS = {
    "date": "Date",
    "time_point": "Time Point",
    "a_raw": "Absorbance",
    "df": "Dilution Factor",
    "a_corrected": "Corrected",
    "notes": "Notes",
}

YELLOW = (1.0, 1.0, 0.0)
SAMPLE_LABEL = re.compile(r"(\d{1,2})elpmaS")  # "Sample 12" stands beside its row from the bottom up: "21elpmaS"
INITIALS_ONLY = re.compile(r"^[A-Z.\s,]*/[A-Z.\s,]*$")  # e.g. "AB/CD", "/EF GH", "/"
NAN = float("nan")
DAY = 24 * 60  # minutes

# What can stand beside a value without being part of it: "(average of 3)", "± 0.5", "@ 25 °C", "#3", and the
# date (and time) of a late entry: "12/02/26", "12FEB26 14:30".
REMARK = re.compile(
    r"\([^)]*\)|(?:±|\+/-|@|#|\bat\b)\s*[\d.,]+"
    r"|(?<!\d)\d{1,2}(?:([/.-])\d{1,2}\1"
    r"|[\s-]?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\s-]?)\d{2,4}(?!\d)"
    r"(?:,?\s*\d{1,2}[:.]\d{2}(?!\d))?", re.IGNORECASE)
WORD = re.compile(r"(?:(?<!\w)[-−–])?[\w.,]*\d[\w.,]*")  # any word with a digit in it
# The words that are clearly a number: "0.640", ".640", "0,640", "1.5267g", "2x". The label is for "T46" and "OD600".
NUMBER = re.compile(r"(?P<minus>[-−–])?(?P<label>[^\W\d_]+)?(?P<digits>\d+(?:[.,]\d+)?|(?<!\w)[.,]\d+)[^\W\d_]*[.,]?")
HOURS = re.compile(r"\D*?(\d+(?:[.,]\d+)?)\s*h(?:(?:ou)?rs?)?(?![a-z])\.?[\s,]*(?:(\d+)\s*(?:m(?:in\w*)?)?)?\D*",
                   re.IGNORECASE)
CLOCK = re.compile(r"\D*(?P<hour>\d{1,2})\s*[:.,h]?\s*(?P<minute>\d{2})(?::\d{2})?\s*"
                   r"(?:(?P<half>[ap])\.?\s?m\b)?\D*", re.IGNORECASE)
RATIO = re.compile(r"\D*?1\s*(?::|/|in\b)\s*(\d+(?:[.,]\d+)?)\D*", re.IGNORECASE)
UNDILUTED = r"n/?a|none|neat|undiluted|not diluted|no dilution"


class RecordError(ValueError):
    """FermentIQ's own plain-language reason a file isn't a readable batch record (safe to show visitors)."""


@dataclass
class BatchRecord:
    source: str
    header: dict
    process: pd.DataFrame
    pellets: pd.DataFrame
    od: pd.DataFrame
    signatures: pd.DataFrame  # one row per value cell: table, sample, field, operator, verifier
    notes: list = field(default_factory=list)  # free text from the NOTES boxes


# ---------- small helpers for messy cell text ----------

def clean(cell):
    """Turn a table cell into a stripped string ('' for empty)."""
    return "" if cell is None else str(cell).strip()


def value_text(text):
    """The part of an entry that holds the value: '0.660 x 2 = 1.320' -> '1.320', '6.40 PK 12/02/26' -> '6.40 PK'."""
    return REMARK.sub(" ", text or "").replace("_", " ").rsplit("=", 1)[-1].strip()


def to_number(text, whole=False):
    """The number in a cell: '1.5267g' -> 1.5267, 'T46' -> 46, '0,640' and '.640' -> 0.64, 'N/A' -> NaN.

    Two different numbers ('6.4 6.5'), a limit ('> 2.0') or a typing slip ('1.O57') give NaN, never a guess.
    whole: a reading without decimals, so '1,440' is 1440.
    """
    text = value_text(text)
    numbers, labels = set(), set()
    for word in WORD.findall(text):
        match = NUMBER.fullmatch(word)
        if not match or re.search(r"[<>≤≥]", text):
            return NAN
        digits = match["digits"]
        thousands = whole and re.fullmatch(r"\d{1,3},\d{3}", digits)
        value = float(digits.replace(",", "" if thousands else "."))
        (labels if match["label"] else numbers).add(-value if match["minus"] else value)
    values = numbers or labels  # 'OD600 0.640' is 0.640, but 'T46' is 46
    return values.pop() if len(values) == 1 else NAN


def dilution_factor(text):
    """'2', '2x', '1:2', '1/2' and '1 in 2' -> 2. NaN for '1:1' (it is used for both 1 and 2) and below 1."""
    text = value_text(text)
    ratio = RATIO.fullmatch(text)
    value = to_number(ratio[1] if ratio else text)
    repeated = not ratio and len(WORD.findall(text)) > 1  # '1+1'
    return NAN if value < 1 or repeated or "%" in text or (ratio and value == 1) else value


def time_to_minutes(text):
    """A time point in minutes: 'T= 361 min' and '361' -> 361, '6 h' -> 360, '1 h 30 min' -> 90."""
    hours = HOURS.fullmatch(value_text(text))
    if hours:
        return to_number(hours[1]) * 60 + float(hours[2] or 0)
    return to_number(text, whole=True)


def clock_to_minutes(text):
    """A clock time in minutes after midnight: '0945', '9:45' and '9.45 AM' -> 585, '2:33 PM' -> 873."""
    match = CLOCK.fullmatch(value_text(text))
    if not match:
        return NAN
    hour, minute, half = int(match["hour"]), int(match["minute"]), (match["half"] or "").lower()
    if half and hour <= 12:  # '13:45 PM' is 13:45
        hour = hour % 12 + (12 if half == "p" else 0)
    if minute > 59 or hour * 60 + minute > DAY or (half == "a" and hour > 12):
        return NAN
    return float(hour * 60 + minute)


def diluted_reading(notes, factor):
    """The absorbance of the diluted sample, from a note such as '0.660 x 2 = 1.320' or '2 x 0.660 = 1.320'."""
    calc = re.search(r"([\d.,]*\d)\s*[x×*]\s*([\d.,]*\d)\s*=\s*[\d.,]*\d", notes)
    if not calc:
        return NAN
    first, second = to_number(calc[1]), to_number(calc[2])
    return second if first == factor and second != factor else first


def not_applicable(text):
    return re.fullmatch(r"n\s*[/.]?\s*a\.?", clean(text), re.IGNORECASE) is not None


def explained(text):
    """True when an entry says there is no value, so nobody has to wonder: 'not recorded PK 12/02/26', 'ND'."""
    return re.search(r"\bnot\s+(recorded|measured|taken|done|performed|made|available|determined)\b|^n\.?[dr]\.?$",
                     clean(text), re.IGNORECASE) is not None


def in_words(text):
    """True when a cell says something in words: 'Performed', but not 'N/A', '-' or 'not done'."""
    return bool(re.search(r"[^\W\d_]", text)) and not not_applicable(text) and not explained(text)


def replicate_value(cell, n):
    """OD cells look like 'Sample #1\\n0.172'. Return the text written for replicate n."""
    text = clean(cell)
    return text.replace(f"Sample #{n}", "").strip()


def split_initials(cell):
    """'Operator/Verifier\\nAB /CD' -> ('AB', 'CD'). Missing parts come back as ''."""
    text = clean(cell).replace("Operator/Verifier", "").strip()
    if "/" not in text:
        return text, ""
    operator, verifier = text.split("/", 1)
    return operator.strip(), verifier.strip()


def is_signature_row(row):
    cells = [clean(c) for c in row]
    form_placeholders = {"N/A", "Y/N"}  # look like initials ("N/A") but are printed on the form
    return any("Operator/Verifier" in c for c in cells) or any(
        c and c.replace(" ", "") not in form_placeholders and INITIALS_ONLY.match(c)
        for c in cells
    )


def printed_samples(rows, date_column, before):
    """The sample number of each entry row of a process or OD table, from the label printed beside it.

    A label can be cut into pieces that stand in rows of their own. Where it can't be read, the number is the next
    one after the row above; before: the last number on the page before.
    """
    labels = []
    for row in rows:
        if row[date_column] is not None and not is_signature_row(row):
            labels.append("")
        if labels:
            labels[-1] += "".join("".join(cell or "" for cell in row[:date_column]).split())
    samples = [before]
    for label in labels:
        match = SAMPLE_LABEL.fullmatch(label)
        samples.append(int(match[1][::-1]) if match else samples[-1] + 1)
    return samples[1:]


def find_columns(header_row, keywords):
    """Map our field names to column positions using the header text."""
    positions = {}
    for name, keyword in keywords.items():
        for i, cell in enumerate(header_row):
            if keyword.lower() in clean(cell).lower().replace("\n", " "):
                positions[name] = i
                break
    # "Absorbance" is also in "Corrected Absorbance": two names for one column mean that a heading can't be read
    found = list(positions.values())
    return {name: at for name, at in positions.items() if found.count(at) == 1}


def highlighted_choice(page, row_bbox):
    """Return 'Y' or 'N' if that letter is highlighted yellow inside the row, else ''."""
    x0, top, x1, bottom = row_bbox
    letters = [w for w in page.extract_words() if w["text"] in ("Y", "N")
               and top <= w["top"] <= bottom]
    for rect in page.rects:
        color = rect.get("non_stroking_color")
        if not isinstance(color, (tuple, list)) or tuple(color) != YELLOW:  # greyscale fills are plain floats
            continue
        for w in letters:
            if rect["x0"] - 1 <= w["x0"] <= rect["x1"] + 1 and rect["top"] - 2 <= w["top"] <= rect["bottom"]:
                return w["text"]
    return ""


# ---------- from text to numbers ----------

def minutes_since_start(clock, time_point):
    """For each sample, the minutes since the run started, going by its clock time.

    The start is the one most samples agree on (clock time − time point), so one wrong entry can't shift the
    whole run. The minutes keep counting up after midnight. NaN: there is no clock time, or it can't be right,
    because it isn't between those of the samples around it.
    """
    close = 5  # minutes: a clock time and a time point this near each other agree
    samples = list(zip(clock, time_point))
    starts = [c - t for c, t in samples if not isnan(c - t)] or [c for c in clock if not isnan(c)][:1]
    if not starts:
        return [NAN] * len(samples)
    apart = lambda a, b: abs((a - b + DAY / 2) % DAY - DAY / 2)  # between two times of day
    start = max(starts, key=lambda s: sum(apart(s, other) <= close for other in starts))
    start = (starts[0] if apart(starts[0], start) <= close else start) % DAY  # to the minute, the first one decides

    agreed = {}  # sample -> (day, minutes), where the clock time and the time point agree
    for i, (c, t) in enumerate(samples):
        day = 0 if isnan(c - t) else max(0, round((t - (c - start)) / DAY))
        if abs(c - start + day * DAY - t) <= close:
            agreed[i] = day, c - start + day * DAY

    minutes, day, last = [], 0, -1
    for i, (c, t) in enumerate(samples):
        if i not in agreed:  # its time has to fit between the samples before and after it
            later = next((agreed[j] for j in range(i + 1, len(samples)) if j in agreed), None)
            following = next((c2 - start + day * DAY for c2, _ in samples[i + 1:] if not isnan(c2)), NAN)
            last_day, until = later or (day + isnan(t), following if following > last else inf)
            times = [(d, c - start + d * DAY) for d in range(day, last_day + 1)]
            fits = [(d, m) for d, m in times if last < m < until and (d == day or later or m - last < DAY / 2)]
        day, value = agreed[i] if i in agreed else fits[0] if fits else (day, NAN)
        minutes.append(value)
        last = last if isnan(value) else value
    return minutes


def read_values(record):
    """Work out every number from the text in its cell, and which rows are filled in. Returns the record."""
    process, pellets, od = record.process, record.pellets, record.od
    for table in (process, od):
        table["time_point_min"] = table["raw_time_point"].map(time_to_minutes)
    process["clock_min"] = process["raw_clock_time"].map(clock_to_minutes)
    process["elapsed_min"] = minutes_since_start(process["clock_min"], process["time_point_min"])
    process["rpm"] = process["raw_rpm"].map(partial(to_number, whole=True))
    for name in ("temp_c", "ph_probe", "ph_meter", "gas_slpm"):
        process[name] = process[f"raw_{name}"].map(to_number)
    for name in ("tube_g", "tube_pellet_g", "pellet_g"):
        pellets[name] = pellets[f"raw_{name}"].map(to_number)
    for n in (1, 2):
        od[f"a_raw_{n}"] = od[f"raw_a_raw_{n}"].map(to_number)
        od[f"df_{n}"] = od[f"raw_df_{n}"].map(dilution_factor)
        undiluted = od[f"raw_df_{n}"].str.fullmatch(UNDILUTED, case=False) & od[f"a_raw_{n}"].notna()
        od.loc[undiluted, f"df_{n}"] = 1.0  # "N/A" beside a reading: it wasn't diluted
        od[f"a_corrected_{n}"] = od[f"raw_a_corrected_{n}"].map(to_number)
    od["a_diluted_1"] = [diluted_reading(notes, df) for notes, df in zip(od["raw_notes"], od["df_1"])]

    # "used" = the row holds a reading. A date alone doesn't count, and nor does text that comes with the form
    # ("N/A", or a footnote that spills into an empty pellet row).
    process["used"] = process[["time_point_min", "clock_min", "rpm", "temp_c", "ph_probe", "ph_meter",
                               "gas_slpm"]].notna().any(axis=1)
    od["used"] = od[["time_point_min", "a_raw_1", "a_raw_2", "a_corrected_1", "a_corrected_2"]].notna().any(axis=1)
    pellets["used"] = (pellets[["tube_g", "tube_pellet_g", "pellet_g"]].notna().any(axis=1)
                       | pellets["raw_streak"].map(in_words) | pellets["raw_gram_observations"].map(in_words))
    return record


# ---------- main parser ----------

def printed_pages(texts):
    """The number printed on every page ('BATCH RECORD ... Page 4 of 10'), and those of pages that aren't in the file.

    Samples are numbered by counting the rows of a table, so a page that is missing or there twice would mix them up.
    """
    found = [re.search(r"BATCH RECORD.*?\bPage (\d+) of (\d+)", text, re.DOTALL) for text in texts]
    numbers = [int(match[1]) if match else position for position, match in enumerate(found, start=1)]
    printed = [int(match[1]) for match in found if match]
    if len(printed) != len(set(printed)):
        raise RecordError("this file has the same page of the record twice, so it may hold two records. "
                          "Upload each record as its own PDF")
    total = max((int(match[2]) for match in found if match), default=0)
    return numbers, sorted(set(range(1, total + 1)) - set(printed))


def parse_record(pdf_path, source_name=None):
    """`pdf_path` can be a file path or an open file (e.g. an upload held in memory)."""
    process_rows, pellet_rows, od_rows, signatures, notes = [], [], [], [], []
    header_info = {}
    last_sample = {"process": None, "pellet": None, "od": None}

    def add_signatures(table, sample, row, columns, page_no):
        for name, idx in columns.items():
            if idx >= len(row) or row[idx] is None:
                continue
            operator, verifier = split_initials(row[idx])
            existing = next((s for s in signatures if s["table"] == table
                             and s["sample"] == sample and s["field"] == name), None)
            if existing:  # a signature row split across two pages: fill the blanks
                existing["operator"] = existing["operator"] or operator
                existing["verifier"] = existing["verifier"] or verifier
                if page_no != existing["page"]:
                    existing["page_2"] = page_no  # so a finding can point to both halves
            else:
                signatures.append({"table": table, "sample": sample, "field": name, "page": page_no,
                                   "operator": operator, "verifier": verifier,
                                   "raw": clean(row[idx])})

    with pdfplumber.open(pdf_path) as pdf:
        texts = [page.extract_text() or "" for page in pdf.pages]
        numbers, absent = printed_pages(texts)
        for page_no, text, page in sorted(zip(numbers, texts, pdf.pages), key=lambda item: item[0]):
            if page_no == 1:
                header_info = parse_header(text)
            if "NOTES:" in text:
                note = text.split("NOTES:", 1)[1].strip()
                if note:
                    notes.append({"page": page_no, "text": note})

            tables = page.find_tables()
            if not tables:
                continue
            table = max(tables, key=lambda t: len(t.rows))  # the main form table, not a header fragment
            rows = table.extract()
            header = " ".join(clean(c) for c in rows[0])

            if "Clock Time" in header:
                kind, keywords = "process", PROCESS_COLUMNS
            elif "Microcentrifuge" in header:
                kind, keywords = "pellet", PELLET_COLUMNS
            elif "Absorbance" in header:
                kind, keywords = "od", OD_COLUMNS
            else:
                continue
            cols = find_columns(rows[0], keywords)
            lost = [keyword for name, keyword in keywords.items() if name not in cols]
            if lost:
                raise RecordError(f'page {page_no} has no "{lost[0]}" column. FermentIQ needs every column of the '
                                  "BioFlo 120 form, under its printed heading")
            if kind != "pellet":
                samples = iter(printed_samples(rows[1:], cols["date"], last_sample[kind] or 0))

            for row, row_obj in zip(rows[1:], table.rows[1:]):
                if is_signature_row(row):
                    if last_sample[kind] is not None:
                        sig_cols = dict(cols)
                        if kind == "pellet":
                            sig_cols["gram_performed"] = cols["streak"] + 1
                        add_signatures(kind, last_sample[kind], row, sig_cols, page_no)
                    continue

                if kind == "pellet":
                    first = clean(row[0])
                    if not first.isdigit():
                        continue
                    sample = int(first)
                    record = {"sample": sample, "page": page_no}
                    for name, idx in cols.items():
                        record[f"raw_{name}"] = clean(row[idx])
                    record["raw_gram_performed"] = clean(row[cols["streak"] + 1])
                    record["gram_performed"] = highlighted_choice(page, row_obj.bbox)
                    pellet_rows.append(record)
                    last_sample["pellet"] = sample
                    continue

                if row[cols["date"]] is None:  # a leftover piece of the rotated "Sample N" label
                    continue
                sample = next(samples)
                record = {"sample": sample, "page": page_no}

                if kind == "process":
                    for name, idx in cols.items():
                        record[f"raw_{name}"] = clean(row[idx])
                    process_rows.append(record)
                else:  # OD table: each value column has replicate #1 and #2 side by side
                    record["raw_date"] = clean(row[cols["date"]])
                    record["raw_time_point"] = clean(row[cols["time_point"]])
                    record["raw_notes"] = clean(row[cols["notes"]])
                    for name in ("a_raw", "df", "a_corrected"):
                        for rep in (1, 2):
                            record[f"raw_{name}_{rep}"] = replicate_value(row[cols[name] + rep - 1], rep)
                    od_rows.append(record)
                last_sample[kind] = sample

    if absent and len({len(process_rows), len(pellet_rows), len(od_rows)}) > 1:  # not just a page of notes
        pages = " and ".join([", ".join(map(str, absent[:-1]))] * (len(absent) > 1) + [str(absent[-1])])
        raise RecordError(f"page{'s' * (len(absent) > 1)} {pages} of the record {'are' if len(absent) > 1 else 'is'} "
                          "missing from this file, so its samples can't be matched up. Save the whole record as one PDF")
    tables = {"process": process_rows, "pellet": pellet_rows, "OD600": od_rows}
    missing = [name for name, rows in tables.items() if not rows]
    if missing:
        raise RecordError(f"this doesn't look like a BioFlo 120 batch record: no {', '.join(missing)} table found")

    record = read_values(BatchRecord(
        source=source_name or str(pdf_path),
        header=header_info,
        process=pd.DataFrame(process_rows),
        pellets=pd.DataFrame(pellet_rows),
        od=pd.DataFrame(od_rows),
        signatures=pd.DataFrame(signatures),
        notes=notes,
    ))
    taken = {sample for table in (record.process, record.pellets, record.od)
             for sample in table.loc[table["used"], "sample"]}
    if not taken:
        raise RecordError("this batch record is still empty: no sample has been filled in yet")
    for name, rows in tables.items():  # with a row missing or there twice, readings would be lost or mixed up
        listed = [row["sample"] for row in rows]
        twice = [sample for sample in listed if listed.count(sample) > 1]
        if twice:
            raise RecordError(f"sample {twice[0]} is in the {name} table twice, so this file may hold two records. "
                              "Upload each record as its own PDF")
        lost = sorted(taken.difference(listed))
        if lost:
            raise RecordError(f"the {name} table has no row for sample {lost[0]}, though another table has readings "
                              "for it. Save the whole record as one PDF and try again")
    return record


def parse_header(page_text):
    def grab(pattern):
        match = re.search(pattern, page_text)
        return match.group(1).strip("_ ").strip() if match else ""

    members = grab(r"GROUP MEMBERS \(INITIALS\):\s*(.*)")
    return {
        "organism": grab(r"BATCH RECORD for (.+?) GROWTH"),
        "equipment": grab(r"GROWTH in (.+)"),
        "serial_number": grab(r"SERIAL #\s*(.*)"),
        "group_id": grab(r"GROUP ID:\s*(.*?)\s+GROUP MEMBERS"),
        "members": [m.strip() for m in members.split(",") if m.strip()],
    }
