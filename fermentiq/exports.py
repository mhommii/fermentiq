"""The other downloads, built in memory: findings and data as an Excel workbook, and the charts as images (ZIP)."""

import io
import re
import zipfile
from pathlib import Path

import pandas as pd
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.page import PageMargins
from openpyxl.worksheet.properties import PageSetupProperties

from . import about
from .charts import charts_for, render_png
from .guidance import ISSUE_NAMES, how_to_fix
from .markup import FORM
from .pdf_report import build_pdf
from .report import checked_on, key_figures, no_growth_rate, run_minutes, run_title, sample_note, sample_short, verdict

# ---------- Excel ----------

HEADINGS = {field: heading for _, columns in FORM.values() for field, heading, *_ in columns}
SIGNED = {stored: heading.removesuffix(" #1") for _, columns in FORM.values() for _, heading, stored, _ in columns
          if stored}  # what the initials are about; those of two columns stand together
FIELDS = {**HEADINGS, **{f"{table} table": name for table, (name, _) in FORM.items()},  # what findings are about
          "serial_number": "Serial number", "initials": "Initials", "od notes": HEADINGS["notes"],
          "corrected #2": HEADINGS["a_corrected_2"]}
READ = {"time_point_min": "Time point, as read (min)", "clock_min": "Clock time, as read (min after midnight)",
        "elapsed_min": "Time since the first sample (min)", "a_diluted_1": "Absorbance #1 of the diluted sample"}
WIDTHS = {"Item": 24, "Value": 72, "Setting": 34, "Severity": 10, "Issue": 21, "Field": 18, "Recorded": 20,
          "Should be": 22, "Why it matters": 34, "How to fix": 38, "Corrected by": 14, "Corrected on": 14,
          "Note": 34}  # in characters; longer text wraps
WIDEST = 26  # any other column is as wide as its longest text, up to this
FORMATS = {"Time (min)": "0", "Time point on the form (min)": "0", "OD600": "0.000", "pH probe": "0.00",
           "pH meter": "0.00", "Wet pellet (g)": "0.0000", "Wet cells (g/L)": "0.0", "Start (h)": "0.00",
           "End (h)": "0.00", "μ (1/h)": "0.00", "pH probe at end": "0.00", "Corrected on": "dd/mm/yy"}
TO_FILL_IN = "Corrected by", "Corrected on"
FONT = "Calibri"
SEVERITY_COLORS = {"Critical": "C62828", "Major": "B5501F", "Minor": "8A6100"}
HEAD, BLANK = PatternFill("solid", fgColor="E6EBF2"), PatternFill("solid", fgColor="FFF9E5")
LINE = Side(style="thin", color="C5CDD8")


def field_name(field):
    """What a field is called on the form: 'ph_probe vs ph_meter' -> 'pH reading (probe), pH measured (meter)'."""
    names = [name.split(".")[-1] for name in re.split(", | vs | / ", field)]  # 'process.rpm' is about the RPM
    return ", ".join(FIELDS.get(name, name) for name in names)


def _summary(record, findings, kin):
    df, mu, fit = kin["table"], kin["mu_max"], kin["logistic"]
    organism, equipment, group, run_date = run_title(record, kin)
    counts, minutes = findings["severity"].value_counts(), run_minutes(df)
    if mu:
        growth = [("μmax (1/h)", round(mu["mu_max_per_h"], 4)), ("μmax R²", round(mu["r2"], 4)),
                  ("μmax window", f"S{mu['first_sample']}–S{mu['last_sample']}"),
                  ("Doubling time (min)", round(mu["doubling_time_min"], 1))]
    else:
        growth = [("μmax (1/h)", "–"), ("Why there is no μmax", no_growth_rate(kin)[1])]
    if fit:
        growth += [("Max OD600, logistic K", round(fit["K_od"], 4)), ("Logistic fit R²", round(fit["r2"], 4)),
                   ("Excluded from fit", ", ".join(f"S{s}" for s in fit["excluded_samples"]) or "none")]
    else:
        value, note = key_figures(kin)[2]
        growth += [("Max OD600", value), ("About this max OD600", note)]
    to_do = [("Next step", "Correct each entry on the Findings sheet, and fill in who did it and when.")]
    return pd.DataFrame([
        ("Verdict", verdict(findings)[1]), *(to_do if len(findings) else []),
        ("Critical findings", counts.get("critical", 0)), ("Major findings", counts.get("major", 0)),
        ("Minor findings", counts.get("minor", 0)), *growth,
        ("Source file", Path(record.source).name), ("Organism", organism), ("Equipment", equipment),
        ("Group", group), ("Run date", run_date), ("Samples", len(df)),
        ("Run length (min)", "–" if pd.isna(minutes) else round(minutes)), ("Checked on", checked_on()),
    ], columns=["Item", "Value"])


def _findings(findings):
    """A list to work through: every finding with the fix, and two columns to fill in."""
    return pd.DataFrame({
        "Severity": findings["severity"].astype(str).str.capitalize(),
        "Issue": findings["check"].map(lambda check: ISSUE_NAMES.get(check, check)),
        "Sample": findings["sample"].map(sample_short),
        "Page": findings["page"].map(lambda page: int(page) if str(page).isdigit() else page),
        "Field": findings["field"].map(field_name), "Recorded": findings["recorded"],
        "Should be": findings["expected"], "Why it matters": findings["message"],
        "How to fix": findings["check"].map(how_to_fix), **dict.fromkeys(TO_FILL_IN),
    })


def _form_table(table, rows):
    """One table of the form: every entry as it is written, then what FermentIQ read in it."""
    if not len(rows):
        return rows
    names = {"sample": "Sample", "page": "Page", **READ}
    for field, heading, *_ in FORM[table][1]:
        names |= {f"raw_{field}": heading, field: f"{heading}, as read"}
    return rows[rows["used"]].drop(columns="used").rename(columns=names)


def _signatures(signatures):
    names = {"table": "Table", "sample": "Sample", "field": "Entry", "page": "Page", "operator": "Operator",
             "verifier": "Verifier", "raw": "As written", "page_2": "Continued on page"}
    if not len(signatures):
        return signatures
    return signatures.assign(table=signatures["table"].map(lambda table: FORM[table][0]),
                             field=signatures["field"].map(SIGNED),
                             raw=signatures["raw"].map(lambda text: " ".join(text.split()))).rename(columns=names)


def _excel_safe(frame):
    """Remove control characters Excel files can't hold (a record could contain them) from text cells."""
    clean = lambda v: ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v
    return frame.apply(lambda column: column if pd.api.types.is_numeric_dtype(column) else column.map(clean))


def _width(name, values):
    """As wide as the longest line, up to a limit: longer text wraps. The name of a column wraps between its words."""
    texts = [f"{value:.5g}" if isinstance(value, float) else str(value) for value in values if value is not None]
    longest = max((len(line) for text in texts for line in text.splitlines()), default=0)
    return WIDTHS.get(name) or min(max(longest + 3, max(map(len, name.split())) + 4), WIDEST)  # 4: the filter's button


def _lay_out(sheet):
    """Easy to read on the screen and on paper: text wraps, columns can be filtered, a sheet prints one page wide."""
    for column in sheet.columns:
        name, values = str(column[0].value), [cell.value for cell in column[1:]]
        numbers = any(isinstance(value, (int, float)) for value in values) and name not in ("Value", "Page", "Sample")
        sheet.column_dimensions[column[0].column_letter].width = _width(name, values)
        for cell in column:
            cell.alignment = Alignment(wrap_text=True, vertical="top", horizontal="right" if numbers else "left",
                                       indent=0 if numbers else 1)  # so that a text doesn't touch the number before it
            cell.font = Font(FONT, 11)
            cell.border = Border(bottom=LINE)
            cell.number_format = FORMATS.get(name, "General")
            if cell.data_type == "f":  # text from a PDF like "=HYPERLINK(...)" must stay text, never a formula
                cell.data_type = "s"
            if name in TO_FILL_IN:
                cell.fill, cell.border = BLANK, Border(LINE, LINE, LINE, LINE)
            if name == "Severity" and cell.value in SEVERITY_COLORS:
                cell.font = Font(FONT, 11, bold=True, color=SEVERITY_COLORS[cell.value])
        column[0].font, column[0].fill = Font(FONT, 11, bold=True), HEAD
    sheet.freeze_panes, sheet.print_title_rows = "A2", "1:1"  # the names of the columns stay in view, on paper too
    if sheet.max_column > 2:
        sheet.auto_filter.ref = sheet.dimensions
    sheet.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    sheet.page_setup.orientation, sheet.page_setup.paperSize = "landscape", sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0  # as many pages high as it needs
    sheet.page_margins = PageMargins(left=0.4, right=0.4, top=0.5, bottom=0.6, header=0.25, footer=0.3)
    # &F, &A, &P, &N: Excel fills in the file's name (report.run_id), the sheet's name and the page numbers
    sheet.oddFooter.left.text, sheet.oddFooter.center.text = "&F", "&A"
    sheet.oddFooter.right.text = "Page &P of &N"


def build_excel(record, findings, kin):
    """The findings and the data behind the report as an Excel workbook (bytes)."""
    df = kin["table"]
    samples = df[["sample", "t_min", "time_point_min", "od600", "ph_probe", "ph_meter", "pellet_recomputed_g",
                  "wet_cells_g_per_L"]].assign(note=[sample_note(row) for _, row in df.iterrows()]).rename(columns={
        "sample": "Sample", "t_min": "Time (min)", "time_point_min": "Time point on the form (min)",
        "od600": "OD600", "ph_probe": "pH probe", "ph_meter": "pH meter", "pellet_recomputed_g": "Wet pellet (g)",
        "wet_cells_g_per_L": "Wet cells (g/L)", "note": "Note"})
    rates = kin["rates"].rename(columns={
        "from_sample": "From sample", "to_sample": "To sample", "t_start_h": "Start (h)", "t_end_h": "End (h)",
        "mu_per_h": "μ (1/h)", "ph_probe_end": "pH probe at end", "phase": "Phase"})
    sheets = {"Summary": _summary(record, findings, kin), "Findings": _findings(findings), "Samples": samples,
              "Growth rates": rates, FORM["process"][0]: _form_table("process", record.process),
              FORM["pellet"][0]: _form_table("pellet", record.pellets), FORM["od"][0]: _form_table("od", record.od),
              "Signatures": _signatures(record.signatures),
              "Settings": pd.DataFrame(kin["settings"].as_rows(), columns=["Setting", "Value"])}
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, frame in sheets.items():
            if frame.empty:
                frame = pd.DataFrame({name: ["Nothing to correct." if name == "Findings" else "Nothing in this record."]})
            _excel_safe(frame).to_excel(writer, sheet_name=name, index=False)
            _lay_out(writer.sheets[name])
        writer.book.properties.creator, writer.book.properties.title = about.NAME, "Batch record review"
    return buffer.getvalue()


# ---------- chart images ----------

def build_chart_zip(kin, theme=None):
    """The charts as PNG files in one ZIP (bytes)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, plot_fn in charts_for(kin).items():
            archive.writestr(f"{name}.png", render_png(plot_fn, kin, theme))
    return buffer.getvalue()


def write_all(record, findings, kin, report_dir, theme=None):
    """CLI helper: write the PDF, Excel workbook and chart PNGs next to report.html."""
    report_dir = Path(report_dir)
    (report_dir / "charts").mkdir(parents=True, exist_ok=True)
    (report_dir / "report.pdf").write_bytes(build_pdf(record, findings, kin, theme))
    (report_dir / "data.xlsx").write_bytes(build_excel(record, findings, kin))
    for name, plot_fn in charts_for(kin).items():
        (report_dir / "charts" / f"{name}.png").write_bytes(render_png(plot_fn, kin, theme))
