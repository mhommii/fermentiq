"""Data-integrity and Good Documentation Practice (GDP) checks for a batch record.

Each check looks at the parsed record and returns Findings. Severity levels:
  critical - a recorded number is wrong (affects results)
  major    - a procedure/documentation gap a QA reviewer would ask to correct
  minor    - a style/consistency issue to fix next time
"""

import re
from dataclasses import asdict, dataclass, fields

import numpy as np
import pandas as pd

from .parse_record import DAY, explained, in_words, not_applicable
from .settings import AnalysisSettings

SEVERITY_ORDER = ["critical", "major", "minor"]


@dataclass
class Finding:
    check: str
    severity: str
    sample: object   # sample number, or "all" / "-"
    field: str
    recorded: str
    expected: str
    message: str
    page: str = ""  # where to look in the PDF, e.g. "4" or "4–6"; filled in by run_checks


def used(df):
    return df[df["used"]] if len(df) else df


def row_pages(rows):
    """Every page the given rows are written on (a signature split across pages has a second one)."""
    return [p for col in ("page", "page_2") if col in rows for p in rows[col] if pd.notna(p)]


def form_tables(record):
    return {"process": record.process, "pellet": record.pellets, "od": record.od}


def run_samples(record):
    """Every sample that was taken: it has a reading in at least one of the three tables."""
    return {sample for rows in form_tables(record).values() for sample in used(rows)["sample"]}


# ---------- missing readings ----------

# What the form asks for every sample, named so that a finding reads "blank should be the temperature".
READINGS = {
    "process": {"time_point": "the time point", "clock_time": "the clock time", "rpm": "the agitation (RPM)",
                "temp_c": "the temperature", "ph_probe": "the pH from the probe", "ph_meter": "the pH from the meter",
                "gas_slpm": "the gas flow"},
    "pellet": {"tube_g": "the weight of the empty tube", "tube_pellet_g": "the weight of the tube with the pellet",
               "pellet_g": "the calculated pellet weight", "streak": "the quadrant streak",
               "gram_observations": "the Gram stain result"},
    "od": {"time_point": "the time point", "a_raw_1": "the OD600 reading", "df_1": "the dilution factor"},
}
# These can be left out, so they are only reported when what is written there isn't clearly one value.
OPTIONAL = {"process": {}, "pellet": {}, "od": {
    "a_corrected_1": "the corrected OD600", "a_raw_2": "the second OD600 reading",
    "df_2": "the second dilution factor", "a_corrected_2": "the second corrected OD600"}}
WHOLE_ROW = {"process": "the clock time, temperature, pH and other readings",
             "pellet": "the weights, quadrant streak and Gram stain", "od": "the OD600 reading"}
NUMBER_COLUMN = {"time_point": "time_point_min", "clock_time": "clock_min"}  # the others are named like the field


def has_digit(text):
    return re.search(r"\d", text) is not None


def reading_gaps(record, cfg):
    """(table, sample, field) -> what is written there, for each reading that is missing or isn't clearly one value."""
    gaps = {}
    for table, rows in form_tables(record).items():
        for _, row in used(rows).iterrows():
            no_stain = table == "pellet" and (row["gram_performed"] == "N" or cfg.gram_type == "not applicable")
            for field in [*READINGS[table], *OPTIONAL[table]]:
                text = " ".join(row[f"raw_{field}"].split())
                if field in ("streak", "gram_observations"):  # words, where N/A is an answer too
                    missing = not re.search(r"[^\s\-–—_.?]", text) and not (field == "gram_observations" and no_stain)
                else:
                    missing = pd.isna(row[NUMBER_COLUMN.get(field, field)]) and not explained(text)
                    if field == "df_1" and not_applicable(text):  # nothing was measured, so nothing was diluted
                        missing = False
                if missing and (field in READINGS[table] or has_digit(text)):
                    gaps[table, row["sample"], field] = text or "blank"
    return gaps


def check_readings(record, cfg):
    """Every sample needs every reading, and each entry has to be clearly one value."""
    message = ("The form asks for these readings for every sample. A missing or unclear one is left out of every "
               "result, never guessed.")
    findings = []
    gaps, taken = reading_gaps(record, cfg), run_samples(record)
    for table, rows in form_tables(record).items():
        name = READINGS[table] | OPTIONAL[table]
        filled, entries = used(rows), {}  # entries: (sample, what is written) -> the fields it is written in
        for field in name:
            cells = {sample: text for (t, sample, f), text in gaps.items() if (t, f) == (table, field)}
            texts = list(cells.values())
            if len(cells) == len(filled) > 1 and (len(set(texts)) == 1 or not any(map(has_digit, texts))):
                cells = {"all": max(texts, key=texts.count)}  # never recorded: one finding, not one per sample
            for sample, text in cells.items():
                entries.setdefault((sample, text), []).append(field)
        for sample, text in sorted(entries, key=lambda entry: 0 if entry[0] == "all" else entry[0]):
            fields = entries[sample, text]
            expected = [name[field] for field in fields]
            expected = f"{', '.join(expected[:-1])} and {expected[-1]}" if len(expected) > 1 else expected[0]
            if has_digit(text):
                expected = f"one clear value for {expected}"
            pages = row_pages(filled if sample == "all" else filled[filled["sample"] == sample])
            findings.append(Finding("missing_reading", "major", sample, ", ".join(fields), text, expected, message,
                                    page=page_span(pages)))
        empty = rows[~rows["used"] & rows["sample"].isin(taken)]
        empty = empty[~empty[[f"raw_{field}" for field in READINGS[table]]].map(explained).any(axis=1)]
        if len(empty):
            samples = "all" if len(empty) == len(taken) > 1 else ", ".join(map(str, empty["sample"]))
            blank = (empty[[f"raw_{field}" for field in READINGS[table]]] == "").any(axis=None)
            findings.append(Finding(
                "missing_reading", "major", samples, f"{table} table", "blank" if blank else "N/A", WHOLE_ROW[table],
                message, page=page_span(row_pages(empty))))
    return findings


# ---------- calculations ----------

def number_range(values, digits):
    """From the smallest to the largest value, such as '0.13–0.28'. One number if they are the same."""
    low, high = f"{values.min():.{digits}f}", f"{values.max():.{digits}f}"
    return low if low == high else f"{low}–{high}"


def check_pellet_math(record, cfg):
    findings = []
    p = used(record.pellets)
    for _, row in p.iterrows():
        actual = row["tube_pellet_g"] - row["tube_g"]
        if actual < 0:
            findings.append(Finding(
                "pellet_negative", "critical", row["sample"], "tube_pellet_g",
                f"{row['tube_pellet_g']:.4f} g", f"more than {row['tube_g']:.4f} g",
                "Tube + pellet weighs LESS than the empty tube, so one of the weights is wrong."))
        if abs(actual - row["pellet_g"]) > cfg.pellet_tolerance_g:
            weights = f"{row['tube_pellet_g']:.4f}\u00a0−\u00a0{row['tube_g']:.4f}"  # stays on one line
            if actual > 0:
                expected, message = f"{actual:.4f} g", f"Calculated pellet weight doesn't match {weights}."
            else:  # never tell anyone to write down a pellet that weighs nothing or less
                expected = "recalculated once the tube weights are corrected"
                message = f"{weights} gives {actual:.4f} g, which can't be the weight of a pellet.".replace("-", "−")
            findings.append(Finding("pellet_calc", "critical", row["sample"], "pellet_g",
                                    f"{row['pellet_g']:.4f} g", expected, message))
    return findings


def check_copied_values(record, cfg):
    """A tube weight identical to the previous sample's tube+pellet weight is a likely copy error."""
    findings = []
    p = used(record.pellets).reset_index(drop=True)
    for i in range(1, len(p)):
        if p.loc[i, "tube_g"] == p.loc[i - 1, "tube_pellet_g"]:
            findings.append(Finding(
                "copied_value", "major", p.loc[i, "sample"], "tube_g",
                f"{p.loc[i, 'tube_g']:.4f} g", "an independent weighing",
                f"Tube weight equals sample {p.loc[i - 1, 'sample']}'s tube+pellet weight, "
                "which suggests it was copied rather than weighed."))
    return findings


def check_od(record, cfg):
    findings = []
    od = used(record.od)
    for _, row in od.iterrows():
        a, df = row["a_raw_1"], row["df_1"]
        if a >= cfg.od_linear_limit and df == 1:
            findings.append(Finding(
                "od_not_diluted", "major", row["sample"], "a_raw_1", f"{a:.3f}", "diluted",
                "Absorbance >= 1.0 but no dilution was made."))
        elif cfg.od_warning_level <= a < cfg.od_linear_limit and df == 1:
            findings.append(Finding(
                "od_near_saturation", "major", row["sample"], "a_raw_1", f"{a:.3f}",
                f"below {cfg.od_warning_level}, or diluted",
                "Reading is close to the spectrophotometer's linear limit and was not diluted, "
                "so it is probably underestimated. Compare undiluted vs diluted readings of later samples."))
        if df > 1:
            if np.isnan(row["a_corrected_1"]):
                if not has_digit(row["raw_a_corrected_1"]):  # an entry that can't be read is check_readings' finding
                    findings.append(Finding("od_corrected_missing", "major", row["sample"], "a_corrected_1",
                                            row["raw_a_corrected_1"] or "blank", "the dilution factor times A",
                                            "Diluted sample has no corrected absorbance."))
            elif not np.isnan(row["a_diluted_1"]) and abs(row["a_diluted_1"] * df - row["a_corrected_1"]) > 0.002:
                findings.append(Finding(
                    "od_corrected_calc", "critical", row["sample"], "a_corrected_1",
                    f"{row['a_corrected_1']:.3f}", f"{row['a_diluted_1'] * df:.3f}",
                    "Corrected absorbance doesn't equal DF x diluted absorbance."))
    undiluted_na = od[(od["df_1"] == 1) & (od["raw_a_corrected_1"].str.upper() == "N/A")]
    if len(undiluted_na):
        findings.append(Finding(
            "od_corrected_na", "minor", ", ".join(map(str, undiluted_na["sample"])), "a_corrected_1",
            "N/A", "the same as A (DF = 1)",
            "Corrected absorbance column is 'N/A' for undiluted samples. With DF = 1 it should repeat A, "
            "so the final value is recorded in one consistent column."))
    if len(od) and (od["raw_a_raw_2"].str.upper().isin(["N/A", ""])).all():
        findings.append(Finding(
            "od_replicate_missing", "major", "all", "a_raw_2", "N/A for every sample", "a second measurement",
            "The form says two separate samples are measured for absorbance, but replicate #2 was never "
            "recorded. Without replicates there's no estimate of measurement error."))
    return findings


# ---------- time ----------

def lacks_unit(row):
    """Is this row's time point clear, but written without its unit?"""
    return pd.notna(row["time_point_min"]) and not re.search(r"min|\d\s*(h|')", row["raw_time_point"].lower())


def check_times(record, cfg):
    findings = []
    proc = used(record.process)
    clock = lambda minutes: "{:02d}{:02d}".format(*divmod(round(minutes) % DAY, 60))  # 873 -> '1433'
    start = (proc["clock_min"] - proc["elapsed_min"]).max()  # the clock time at 0 minutes
    for _, row in proc.iterrows():
        time_point, elapsed = row["time_point_min"], row["elapsed_min"]
        if pd.notna(row["clock_min"]) and pd.isna(elapsed):
            right = start + time_point  # NaN when there is no time point to go by
            expected = "a time between those of the samples around it"
            message = "This clock time can't be right: it isn't between those of the samples around it."
            if abs((right - row["clock_min"]) % DAY - DAY / 2) <= cfg.time_tolerance_min:
                expected = clock(row["clock_min"] + DAY / 2)
                message = "As written, this clock time is 12 hours off. The form uses the 24-hour clock."
            elif pd.notna(right):
                expected = f"about {clock(right)}, going by the time point"
            findings.append(Finding("time_vs_clock", "major", row["sample"], "clock_time",
                                    " ".join(row["raw_clock_time"].split()), expected, message))
        elif abs(elapsed - time_point) > cfg.time_tolerance_min:
            findings.append(Finding(
                "time_vs_clock", "major", row["sample"], "time_point",
                f"{time_point:.0f} min", f"{elapsed:.0f} min (from clock time)",
                "Recorded time point doesn't match the elapsed clock time."))
    merged = proc.merge(used(record.od), on="sample", suffixes=("_process", "_od"))
    for _, row in merged.iterrows():
        on_process, on_od, by_clock = row["time_point_min_process"], row["time_point_min_od"], row["elapsed_min"]
        if abs(on_process - on_od) > cfg.time_tolerance_min:
            recorded, expected = f"{on_od:.0f} min on OD page", f"{on_process:.0f} min on process page"
            if abs(on_od - by_clock) < abs(on_process - by_clock):  # the wrong time is on the process page
                recorded, expected = expected, recorded
            findings.append(Finding(
                "time_cross_page", "major", row["sample"], "time_point", recorded,
                expected + ("" if pd.isna(by_clock) else f" (clock: {by_clock:.0f} min)"),
                "The same sample has different time points on different pages."))
    no_unit = [row for table in (proc, used(record.od)) for _, row in table.iterrows() if lacks_unit(row)]
    if no_unit:
        samples = sorted({str(r["sample"]) for r in no_unit}, key=int)
        findings.append(Finding("time_units", "minor", ", ".join(samples), "time_point",
                                "number without unit", "a number with its unit, such as 'T = 332 min'",
                                "Time point written without units.",
                                page=page_span(row_pages(pd.DataFrame(no_unit)))))
    return findings


# ---------- process ----------

def check_process(record, cfg):
    findings = []
    proc = used(record.process)
    offset = proc["ph_probe"] - proc["ph_meter"]
    if (offset.abs() > cfg.ph_offset_tolerance).any():
        if offset.min() < 0 < offset.max():
            recorded = f"probe up to {-offset.min():.2f} lower and {offset.max():.2f} higher"
        else:
            size = offset.abs()
            recorded = (f"probe {'higher' if offset.max() > 0 else 'lower'} by {number_range(size, 2)} "
                        f"(mean {size.mean():.2f})")
        findings.append(Finding(
            "ph_offset", "major", "all", "ph_probe vs ph_meter", recorded,
            f"within ±{cfg.ph_offset_tolerance}",
            "The bioreactor pH probe and the bench pH meter disagree throughout the run. "
            "One of them (often the in-line probe) needs recalibration."))
    for _, row in proc.iterrows():
        if abs(row["temp_c"] - cfg.temp_setpoint_c) > cfg.temp_tolerance_c:
            findings.append(Finding("temp_deviation", "major", row["sample"], "temp_c", f"{row['temp_c']}",
                                    f"{cfg.temp_setpoint_c} ± {cfg.temp_tolerance_c}", "Temperature out of range."))
    for col in ("rpm", "gas_slpm"):
        values = sorted(proc[col].dropna().unique())
        if len(values) > 1:
            findings.append(Finding("setpoint_change", "major", "all", col, ", ".join(f"{v:g}" for v in values),
                                    "constant", f"{col} changed during the run; document the reason."))
    return findings


def check_pellet_vs_od(record, cfg):
    """Cell mass should rise with OD. If it doesn't, the pellet method is unreliable."""
    p = used(record.pellets).merge(used(record.od), on="sample")
    p["pellet_actual"] = p["tube_pellet_g"] - p["tube_g"]
    p["od"] = np.where(p["df_1"] > 1, p["a_corrected_1"], p["a_raw_1"])
    valid = p[(p["pellet_actual"] > 0) & p["od"].notna()]
    if len(valid) < 4:
        return []
    r = np.corrcoef(valid["od"], valid["pellet_actual"])[0, 1]
    if r < 0.5:
        return [Finding(
            "pellet_vs_od", "major", "all", "pellet_g", f"correlation with OD r = {r:.2f}", "close to 1",
            "Pellet weights don't rise with OD600. As a rough rule of thumb, OD600 = 1 is only ~1–2 mg of wet "
            f"E. coli per mL; these pellets are {number_range(valid['pellet_actual'] * 1000, 0)} mg. Leftover medium "
            "or weighing variation may dominate. Remove supernatant completely, or use a larger volume / dry cell "
            "weight.")]
    return []


def check_gram(record, cfg):
    findings = []
    p = used(record.pellets)
    organism = cfg.organism_for(record) or "The organism"
    # the stain color that contradicts the expected Gram type
    wrong_color = {"negative": ("purple", "pink/red (Gram-negative)",
                                "Purple suggests under-decolorization or a staining step was missed."),
                   "positive": ("pink", "purple (Gram-positive)",
                                "Pink suggests over-decolorization or an old culture losing Gram-positivity.")}
    for _, row in p.iterrows():
        obs = row["raw_gram_observations"].lower()
        if cfg.gram_type in wrong_color and wrong_color[cfg.gram_type][0] in obs:
            color, expected, cause = wrong_color[cfg.gram_type]
            findings.append(Finding(
                "gram_inconsistent", "major", row["sample"], "gram_observations",
                row["raw_gram_observations"].replace("\n", " "), expected,
                f"{organism} is Gram-{cfg.gram_type} and should stain {expected.split(' ')[0]}. {cause}"))
        if row["gram_performed"] not in ("Y", "N"):
            findings.append(Finding("gram_selection_missing", "minor", row["sample"], "gram_performed",
                                    "nothing selected", "Y or N", "Gram stain Y/N not selected."))
    selected_by_highlight = p["gram_performed"].isin(["Y", "N"]).all()
    if selected_by_highlight and len(p):
        findings.append(Finding(
            "highlight_selection", "minor", "all", "gram_performed", "Y chosen by yellow highlight",
            "circled, with the other choice struck through",
            "Highlighting isn't a GDP-compliant way to record a choice. It may not show on copies or scans."))
    return findings


# ---------- Good Documentation Practice ----------

def normalize_initials(text):
    return re.sub(r"[.\s]", "", text.upper())


def check_signatures(record, cfg):
    findings = []
    sig = record.signatures
    used_samples = {
        "process": set(used(record.process)["sample"]),
        "pellet": set(used(record.pellets)["sample"]),
        "od": set(used(record.od)["sample"]),
    }
    sig = sig[sig.apply(lambda r: r["sample"] in used_samples[r["table"]], axis=1)]

    no_entry = {cell for cell, text in reading_gaps(record, cfg).items() if not has_digit(text)}
    for _, row in sig.iterrows():
        missing = [who for who in ("operator", "verifier") if not row[who]]
        if missing and any((row["table"], row["sample"], row["field"] + end) in no_entry for end in ("", "_1")):
            continue  # there is nothing to initial yet: check_readings asks for the reading, with initials
        if missing:
            findings.append(Finding(
                "initials_missing", "major", row["sample"], f"{row['table']}.{row['field']}",
                row["raw"].replace("Operator/Verifier", "").strip() or "blank",
                "initials of the operator and the verifier",
                f"Missing {' and '.join(missing)} initials."))
        elif normalize_initials(row["operator"]) == normalize_initials(row["verifier"]):
            findings.append(Finding(
                "self_verified", "major", row["sample"], f"{row['table']}.{row['field']}",
                f"{row['operator']}/{row['verifier']}", "two different people",
                "Operator and verifier are the same person."))

    members = {normalize_initials(m) for m in record.header.get("members", [])}
    unknown = {}
    for _, row in sig.iterrows():
        for person in (row["operator"], row["verifier"]):
            for token in re.split(r"[,\s]+", person.replace(".", "")):
                if token and normalize_initials(token) not in members:
                    unknown.setdefault(token, []).append(row)
    for token, rows in sorted(unknown.items()):
        samples = sorted({r["sample"] for r in rows})
        findings.append(Finding(
            "initials_unknown", "minor", ", ".join(map(str, samples)), "initials", token,
            "a name on the group member list",
            "These initials are not on the GROUP MEMBERS list, so nobody can tell who made the entry.",
            page=page_span(row_pages(pd.DataFrame(rows)))))
    return findings


def check_header(record, cfg):
    findings = []
    if not record.header.get("serial_number"):
        findings.append(Finding(
            "serial_blank", "major", "-", "serial_number", "blank", "the bioreactor's serial number",
            "Equipment serial number is blank, so the run can't be traced to a specific bioreactor."))
    return findings


def check_unused_rows(record, cfg):
    findings = []
    taken = run_samples(record)
    for name, df in form_tables(record).items():
        entries = [col for col in df if col.startswith("raw_")]
        # a row for a sample that was taken is missing, not unused; one with N/A in every cell is already closed
        unused = df[~df["used"] & ~df["sample"].isin(taken) & (df[entries] == "").any(axis=1)]
        if len(unused):
            findings.append(Finding(
                "unused_rows", "minor", ", ".join(map(str, unused["sample"])), f"{name} table",
                "left blank", "struck through with a line, initials and date",
                "Something could still be added in a row that is left open."))
    return findings


DATE_FORMAT = r"^\d{2}/\d{2}/\d{2}$"


def check_formats(record, cfg):
    findings = []
    dates = pd.concat([used(record.process), used(record.od)])
    bad = dates[~dates["raw_date"].str.match(DATE_FORMAT)]
    if len(bad):
        findings.append(Finding("date_format", "minor", ", ".join(map(str, sorted(set(bad["sample"])))),
                                "date", ", ".join(sorted({date or "blank" for date in bad["raw_date"]})),
                                "in the form DD/MM/YY", "Date not written in the form's DD/MM/YY format.",
                                page=page_span(row_pages(bad))))

    p = used(record.pellets)
    with_units = p[p["raw_tube_g"].str.contains(r"[a-zA-Z]", regex=True) & p["tube_g"].notna()]
    if len(with_units):
        findings.append(Finding("units_in_value", "minor", ", ".join(map(str, with_units["sample"])), "tube_g",
                                ", ".join(with_units["raw_tube_g"]),
                                "a number only (the unit is in the heading)",
                                "Units written inside numeric cells. This is inconsistent with other rows."))

    terms = [term for term in p["raw_streak"].str.replace("\n", " ").unique() if in_words(term)]
    if len(terms) > 1:
        findings.append(Finding(
            "inconsistent_terms", "minor", "all", "streak", "; ".join(terms), "one standard word, such as 'Performed'",
            "Quadrant streak was recorded with many different, informal words. Use one standard term."))

    od = used(record.od)
    blank = od[(od["raw_notes"] == "") | (od["raw_a_corrected_2"] == "")]
    if len(blank):
        findings.append(Finding("blank_cells", "minor", ", ".join(map(str, blank["sample"])), "od notes / corrected #2",
                                "blank", "N/A", "Empty cells in used rows should say N/A."))
    return findings


ALL_CHECKS = [
    check_header, check_readings, check_pellet_math, check_copied_values, check_od, check_times, check_process,
    check_pellet_vs_od, check_gram, check_signatures, check_unused_rows, check_formats,
]


# ---------- page numbers ----------

# Which table(s) of the form each check looks at, so a finding can point to its page.
CHECK_TABLES = {
    "pellet_calc": ("pellet",), "pellet_negative": ("pellet",), "copied_value": ("pellet",),
    "pellet_vs_od": ("pellet",), "gram_inconsistent": ("pellet",), "gram_selection_missing": ("pellet",),
    "highlight_selection": ("pellet",), "inconsistent_terms": ("pellet",), "units_in_value": ("pellet",),
    "od_not_diluted": ("od",), "od_near_saturation": ("od",), "od_corrected_calc": ("od",),
    "od_corrected_missing": ("od",), "od_corrected_na": ("od",), "od_replicate_missing": ("od",),
    "blank_cells": ("od",),
    "time_vs_clock": ("process",), "ph_offset": ("process",), "temp_deviation": ("process",),
    "setpoint_change": ("process",),
    "time_cross_page": ("process", "od"), "time_units": ("process", "od"), "date_format": ("process", "od"),
    "missing_reading": ("process", "pellet", "od"),
    "initials_missing": ("signatures",), "self_verified": ("signatures",), "initials_unknown": ("signatures",),
    "serial_blank": ("header",), "unused_rows": (),  # unused_rows names its table in the field
}


# Checks whose "expected" text can be the right number, worked out here, rather than a rule to follow.
CORRECTED = {"pellet_calc", "od_corrected_calc", "time_vs_clock"}


def is_correction(finding):
    """True when the finding gives the number that should replace the recorded one."""
    return finding["check"] in CORRECTED and str(finding["expected"])[:1].isdigit()


def page_span(pages):
    """[4, 5, 6, 9] -> '4–6, 9' (an en dash for runs of pages)."""
    pages = sorted({int(p) for p in pages if pd.notna(p)})
    parts, start = [], None
    for i, page in enumerate(pages):
        if start is None:
            start = page
        if i + 1 == len(pages) or pages[i + 1] != page + 1:
            parts.append(str(start) if start == page else f"{start}–{page}")
            start = None
    return ", ".join(parts)


def finding_page(record, finding):
    """The page(s) of the PDF where a finding's entries are written."""
    if finding.check == "serial_blank":
        return "1"  # the header is on the first page
    tables = form_tables(record)
    names = CHECK_TABLES.get(finding.check, ())
    if finding.check == "unused_rows":
        names = (finding.field.split()[0],)  # "pellet table" -> pellet
    sample = str(finding.sample)
    samples = None if sample in ("all", "-") else {s.strip() for s in sample.split(",")}
    pages = []
    for name in names:
        if name == "signatures":
            rows = record.signatures
            if not {"table", "field", "sample"} <= set(rows.columns):  # no signatures were read
                continue
            if "." in finding.field:  # "process.gas_slpm": one signature cell
                table, field = finding.field.split(".", 1)
                rows = rows[(rows["table"] == table) & (rows["field"] == field)]
        else:
            rows = tables[name]
            if finding.check != "unused_rows":
                rows = used(rows)
        if len(rows) and "sample" in rows:
            if samples is not None:
                rows = rows[rows["sample"].astype(str).isin(samples)]
            pages += row_pages(rows)
    return page_span(pages)


def run_checks(record, cfg=None):
    """Run every check and return the findings as a DataFrame, most severe first."""
    cfg = cfg or AnalysisSettings()
    findings = [f for check in ALL_CHECKS for f in check(record, cfg)]
    for finding in findings:
        finding.page = finding.page or finding_page(record, finding)  # a check may already know the page
    # the column names are given so a record with nothing to flag still has a severity column to count
    df = pd.DataFrame([asdict(f) for f in findings], columns=[field.name for field in fields(Finding)])
    df["severity"] = pd.Categorical(df["severity"], SEVERITY_ORDER, ordered=True)
    return df.sort_values(["severity", "check"], kind="stable").reset_index(drop=True)
