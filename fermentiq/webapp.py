"""The pages of the FermentIQ web app: the landing page with the upload box, and the review of a record.

Privacy: uploads are analyzed in memory for this browser session only. Nothing from the
file is saved to disk, logged, or shared between visitors. Every upload goes through
fermentiq/safe_parse.py (real-PDF check, page limit, time limit).

Which page is open is part of the web address (?view=sample, ?view=upload), so the browser's Back button returns
to the landing page and the sample review has a link of its own.
"""

import os
from pathlib import Path

import streamlit as st

from . import about, live_charts, markup, webview
from .charts import NO_CHART, charts_for
from .checks import run_checks
from .exports import build_chart_zip, build_excel, build_pdf
from .hero import hero_html, picture_facts
from .html_report import ISSUE_NAMES, SEVERITY_LABELS, build_html_report, run_title
from .kinetics import MIN_SAMPLES, analyze
from .parse_record import RecordError
from .report import md_escape, ph_comparison, run_id, run_minutes
from .safe_parse import MAX_PAGES, UNREADABLE, UploadRejected, parse_upload
from .settings import GRAM_TYPES, AnalysisSettings
from .style import DEFAULT_THEME, THEMES

# anonymized public demo record (FERMENTIQ_SAMPLE_PDF lets tests point elsewhere). Visitors open the copy in static/.
SAMPLE_PDF = Path(os.environ.get("FERMENTIQ_SAMPLE_PDF",
                                 Path(__file__).parents[1] / "samples" / "sample_batch_record.pdf"))
SAMPLE_NAME = "Sample batch record (anonymized)"
SAMPLE_LINK = "app/static/sample_batch_record.pdf"
WORDMARK = Path(__file__).parents[1] / "static" / "wordmark.svg"
DEFAULTS = AnalysisSettings()
EDITABLE = ("organism", "gram_type", "pellet_volume_ml", "temp_setpoint_c", "temp_tolerance_c", "od_linear_limit",
            "od_warning_level", "ph_offset_tolerance")  # the settings a visitor can change
CHOICES = {"theme": DEFAULT_THEME, **{f"set_{name}": getattr(DEFAULTS, name) for name in EDITABLE}}
LIVE_CHARTS = {"growth_curve": live_charts.growth, "specific_growth_rate": live_charts.ln_od, "ph": live_charts.ph,
               "pellet_vs_od": live_charts.pellet}
state = st.session_state  # Streamlit keeps a separate one for every visitor


def main(code_stamp):
    # everything about a visitor's files stays in memory, for this browser session only
    state.setdefault("submitted", [])  # (file id, name, bytes) the visitor chose
    state.setdefault("records", {})  # file id -> parsed record, so changing a setting doesn't re-read the PDF
    state.setdefault("analyses", {})  # file id -> (settings, result), the latest
    state.setdefault("reports", {})  # file id -> ((settings, theme), full report page), the latest
    for name, start in CHOICES.items():  # set here, not by the menus, so they survive while no menu is on the page
        state[name] = state.get(name, start)
    st.html(webview.STYLE + markup.STYLE)
    with st.container(key="back_button"):
        st.html(webview.BACK_BUTTON, unsafe_allow_javascript=True)
    st.logo(str(WORDMARK), size="large")

    view = st.query_params.get("view")
    if view != "upload":
        state.submitted = []  # the visitor left their review: forget the files
    sources = [("sample", SAMPLE_NAME, None)] if view == "sample" and SAMPLE_PDF.exists() else list(state.submitted)
    for store in (state.records, state.analyses, state.reports):  # and what was worked out from them
        for key in set(store) - {key for key, _, _ in sources}:
            del store[key]

    if sources:
        st.empty()  # takes the landing page's place, so it is gone at once instead of when the review is ready
        review_page(sources, code_stamp)
    else:
        with st.container(key="landing"):
            landing_page(code_stamp)


# ---------- what the buttons do ----------

def numbered(names):
    """Files with the same name get a number, so they can be told apart in the list: a.pdf, a.pdf (2)."""
    return [name if names[:i].count(name) == 0 else f"{name} ({names[:i].count(name) + 1})"
            for i, name in enumerate(names)]


def check_uploads():
    """Keep the chosen files in memory for this session and open their review."""
    files = state.get("landing_uploads") or []
    state.submitted = [(f.file_id, name, f.getvalue()) for f, name in zip(files, numbered([f.name for f in files]))]
    st.query_params["view"] = "upload"


def open_sample():
    st.query_params["view"] = "sample"


def check_another():
    """Back to the landing page, where the files are dropped from memory."""
    st.query_params.clear()


def reset_settings():
    for name in EDITABLE:
        state[f"set_{name}"] = getattr(DEFAULTS, name)


# ---------- reading and checking (in memory) ----------

@st.cache_resource(show_spinner=False, max_entries=1)
def sample_record(code_stamp):
    """The public sample record, read once for every visitor. Uploads are never cached this way."""
    return parse_upload(SAMPLE_PDF.read_bytes(), SAMPLE_NAME)


@st.cache_data(show_spinner=False, max_entries=1)
def sample_results(code_stamp):
    """For the landing page: the picture, and what each check found in the sample (check -> severity, count)."""
    record = sample_record(code_stamp)
    findings, kin = run_checks(record), analyze(record)
    found = {check: (str(rows["severity"].iloc[0]), len(rows)) for check, rows in findings.groupby("check")}
    return hero_html(picture_facts(record, findings, kin)), found


def analyse(key, name, data, settings, code_stamp, step=lambda text: None):
    """Check one record: {"record", "findings", "kin"} or {"error"}."""
    checked_with, result = state.analyses.get(key, (None, None))
    unreadable = result and key not in state.records  # and it stays so, whatever the settings are
    if checked_with != settings and not unreadable:
        try:
            if key not in state.records:  # checked and parsed in a separate, time-limited process
                step("Checking it's a real, typed PDF and reading its pages")
                state.records[key] = sample_record(code_stamp) if key == "sample" else parse_upload(data, name)
            record = state.records[key]
            step(f"Running the {len(ISSUE_NAMES)} checks")
            findings = run_checks(record, settings)
            step("Working out the growth kinetics")
            result = {"record": record, "findings": findings, "kin": analyze(record, settings)}
        except (UploadRejected, RecordError) as error:  # FermentIQ's own plain-language reasons
            result = {"error": f"{str(error)[:1].upper()}{str(error)[1:]}."}
        except Exception:  # anything unexpected: a library's message could quote the file, so it isn't shown
            result = {"error": f"{UNREADABLE}."}
        state.analyses[key] = (settings, result)
    return result


# ---------- landing page ----------

def landing_page(code_stamp):
    text, picture = st.columns([1, 1.15], gap="large")
    with text.container(key="pitch"):
        st.title("Find the errors in a batch record before your reviewer does.", anchor=False)
        st.html("<p class='fq-lede'>FermentIQ re-checks every calculation in a BioFlo 120 batch record, flags the "
                "documentation gaps, and works out the growth kinetics. Each finding gives the page and the fix.</p>")
        if st.query_params.get("view") == "upload":  # a review that was refreshed: say why it is gone
            st.info("That review is no longer open, because FermentIQ doesn't keep files. "
                    "Please add your record again.", icon=":material/info:")
        uploads = st.file_uploader("Drop your batch record PDF here, or press Upload", type="pdf",
                                   accept_multiple_files=True, key="landing_uploads")
        if uploads:
            label = "Check this record" if len(uploads) == 1 else f"Check these {len(uploads)} records"
            st.button(label, type="primary", key="submit", on_click=check_uploads, width="stretch")
        if SAMPLE_PDF.exists():
            st.button("Try the sample record", type="secondary" if uploads else "primary", key="try_sample",
                      on_click=open_sample, width="stretch")
        st.caption(":material/description: FermentIQ reads the typed BioFlo 120 batch record. "
                   f"[See the sample PDF]({SAMPLE_LINK})  \n"
                   ":material/lock: Your file is read in memory for this visit only. It is never saved or logged.")
    with picture.container(key="picture"):
        slot = st.empty()
    found = {}
    if SAMPLE_PDF.exists():
        try:
            frame, found = sample_results(code_stamp)
            slot.iframe(frame, height="content")
        except Exception:  # the picture is decoration: the page works without it
            pass
    st.html(webview.checks_index(found))
    st.space("small")
    st.html("<section class='fq fq-two'><div><h2>Files it can read</h2>"
            "<p>The typed BioFlo 120 <i>E. coli</i> batch record, saved as a PDF of up to "
            f"{MAX_PAGES} pages and {st.get_option('server.maxUploadSize')} MB. Scans, photos and other forms are "
            "turned away with the reason. You can add several records at once; each gets its own review.</p></div>"
            "<div><h2>What happens to your file</h2>"
            "<p>It is read in the server's memory while this page is open, then forgotten. It is never saved, logged "
            "or shown to anyone else.</p></div></section>")
    footer()


def footer():
    st.space("small")
    st.html(f"<footer class='fq fq-foot'>FermentIQ is a biomanufacturing project by {about.AUTHOR}. "
            f"<a href='{about.GITHUB_URL}' target='_blank' rel='noopener'>GitHub</a> and "
            f"<a href='{about.LINKEDIN_URL}' target='_blank' rel='noopener'>LinkedIn</a></footer>")


# ---------- review page ----------

def chosen_settings():
    """The limits from the Settings menu. Read before the menu is drawn, so the page can be built top to bottom."""
    values = {name: state[f"set_{name}"] for name in EDITABLE}
    if values["od_warning_level"] >= values["od_linear_limit"]:  # the menu explains this
        values.update(od_warning_level=DEFAULTS.od_warning_level, od_linear_limit=DEFAULTS.od_linear_limit)
    return AnalysisSettings(**values)


def settings_menu(changed):
    """Limits a reviewer may need to change. The defaults (see main) match the BioFlo 120 E. coli batch record."""
    st.caption("These match the BioFlo 120 E. coli form. Change them only if your experiment differs.")
    st.text_input("Organism", placeholder="As written on the record", key="set_organism")
    st.selectbox("Gram type", GRAM_TYPES, format_func=str.capitalize, key="set_gram_type")
    st.number_input("Culture spun down per pellet (mL)", 0.1, 50.0, step=0.1, key="set_pellet_volume_ml")
    a, b = st.columns(2)
    a.number_input("Temperature (°C)", 0.0, 100.0, step=0.5, key="set_temp_setpoint_c")
    b.number_input("Allowed ± (°C)", 0.1, 10.0, step=0.1, key="set_temp_tolerance_c")
    a, b = st.columns(2)
    a.number_input("Dilute OD from", 0.2, 3.0, step=0.05, key="set_od_linear_limit")
    b.number_input("Flag OD from", 0.1, 3.0, step=0.05, key="set_od_warning_level")
    if state.set_od_warning_level >= state.set_od_linear_limit:
        st.warning("“Flag OD from” must be below “Dilute OD from”. Until it is, the usual limits are used for both.")
    st.number_input("Allowed pH difference, probe and meter", 0.01, 1.0, step=0.01, key="set_ph_offset_tolerance")
    st.button("Back to the usual settings", icon=":material/undo:", key="reset_settings", on_click=reset_settings,
              disabled=not changed, width="stretch")


def review_page(sources, code_stamp):
    settings = chosen_settings()
    if all(key in state.analyses for key, _, _ in sources):
        page = st.container()  # already read: update in place, so open menus and tabs stay open
        results = [analyse(*source, settings, code_stamp) for source in sources]
    else:
        slot = st.empty()  # new files: their progress takes the place of whatever was on the page
        with slot.status("Checking the record", expanded=True) as progress:
            if len(sources) == 1:
                results = [analyse(*sources[0], settings, code_stamp, step=st.write)]
            else:
                results = []
                for number, source in enumerate(sources, start=1):
                    progress.update(label=f"Checking record {number} of {len(sources)}", expanded=True)
                    results.append(analyse(*source, settings, code_stamp))
                    st.write(f"{md_escape(source[1])}: {outcome(results[-1])}")
        page = slot.container()
    with page:
        chosen = record_list(sources, results) if len(sources) > 1 else 0
        key, name, _ = sources[chosen]
        if "error" in results[chosen]:
            show_problem(name, results[chosen]["error"])
        else:
            show_review(key, name, settings, results[chosen])
        footer()


def outcome(result):
    """One file's result in a few words, with what needs attention in bold: '**4 critical**, 10 major, 12 minor'."""
    if "error" in result:
        return "**Couldn't be checked**"
    counts = result["findings"]["severity"].value_counts()
    found = [f"{counts[key]} {key}" for key in SEVERITY_LABELS if counts.get(key)]
    return ", ".join(f"**{text}**" if text.endswith("critical") else text for text in found) or "Nothing to correct"


def record_list(sources, results):
    """Several files: each with its result, so the one that needs attention stands out. Returns the chosen one."""
    return st.radio(f"Your {len(sources)} records", range(len(sources)), key="which_record",
                    format_func=lambda i: md_escape(sources[i][1]), width="stretch",
                    captions=[outcome(result) for result in results])


def check_another_button():
    st.button("Check another", icon=":material/upload_file:", key="check_another", on_click=check_another)


def show_problem(name, reason):
    st.html(webview.problem_title(name))
    st.error(md_escape(reason), icon=":material/error:")
    st.markdown(f"FermentIQ reads the typed BioFlo 120 batch record, saved as a PDF of up to {MAX_PAGES} pages. "
                "Save the record as a PDF from the program it was typed in, then try again.")
    check_another_button()


def show_review(key, name, settings, result):
    record, findings, kin = result["record"], result["findings"], result["kin"]
    df = kin["table"]
    changed = any(state[f"set_{field}"] != getattr(DEFAULTS, field) for field in EDITABLE)
    with st.container(horizontal=True, vertical_alignment="top", key="review_top"):
        st.html(webview.report_title(run_title(record, kin), name, len(df), run_minutes(df)), width="stretch")
        with st.container(horizontal=True, width="content", key="actions"):
            with st.popover("Download", icon=":material/download:", type="primary"):
                download_menu(result)
            with st.popover("Settings changed" if changed else "Settings", icon=":material/tune:"):
                settings_menu(changed)
            check_another_button()
    st.html(webview.result_panel(findings, kin))
    findings_tab, record_tab, questions_tab, growth_tab, process_tab, report_tab = st.tabs(
        ["Findings", "Record", "Questions", "Growth", "Process", "Report"], key="review_tabs")
    with findings_tab:
        findings_panel(findings)
    with record_tab:
        record_panel(key, record, findings)
    questions_tab.html(webview.questions(findings, df))
    with growth_tab:
        growth_panel(findings, kin)
    with process_tab:
        process_panel(kin)
    with report_tab:  # last, because its charts take the longest to draw
        st.caption(f"This is the report you download, in the {THEMES[state.theme].label} look. "
                   "You can change the look under Download.")
        st.iframe(full_report(key, settings, result), height="content")


def full_report(key, settings, result):
    """The downloadable page in the chosen look, drawn again only when a setting or the look changes."""
    drawn_with, page = state.reports.get(key, (None, None))
    if drawn_with != (settings, state.theme):
        page = build_html_report(result["record"], result["findings"], result["kin"], state.theme)
        state.reports[key] = ((settings, state.theme), page)
    return page


def download_menu(result):
    record, findings, kin, name = result["record"], result["findings"], result["kin"], run_id(result["record"])
    theme = st.selectbox("Look of the report", list(THEMES), key="theme", format_func=lambda k: THEMES[k].label)
    st.caption(THEMES[theme].description)
    st.download_button("Report (PDF)", lambda: build_pdf(record, findings, kin, theme),
                       file_name=f"{name}_report.pdf", mime="application/pdf", icon=":material/picture_as_pdf:",
                       width="stretch")
    st.download_button("Report (web page)", lambda: build_html_report(record, findings, kin, theme),
                       file_name=f"{name}_report.html", mime="text/html", icon=":material/language:", width="stretch")
    st.download_button("Data (Excel)", lambda: build_excel(record, findings, kin), file_name=f"{name}_data.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       icon=":material/table_view:", width="stretch")
    st.download_button("Charts (images)", lambda: build_chart_zip(kin, theme), file_name=f"{name}_charts.zip",
                       mime="application/zip", icon=":material/image:", disabled=not charts_for(kin), width="stretch")


@st.fragment  # a filter click redraws only this list, not the charts and the full report
def findings_panel(findings):
    if findings.empty:
        st.html(f"<p class='fq'>Nothing to correct: all {len(ISSUE_NAMES)} checks passed.</p>")
        return
    counts = findings["severity"].value_counts()
    # the choices say what they do, so the names of the two rows are only read aloud
    with st.container(horizontal=True, gap="large", key="filters"):
        chosen = st.pills("Show", list(SEVERITY_LABELS), selection_mode="multi", default=["critical", "major"],
                          key="severities", format_func=lambda k: f"{SEVERITY_LABELS[k]} {counts.get(k, 0)}",
                          label_visibility="collapsed")
        group_by = st.pills("Group by", ["Severity", "Page", "Sample"], default="Severity", required=True,
                            key="group_by", format_func=lambda name: f"By {name.lower()}",
                            label_visibility="collapsed")
    shown = findings[findings["severity"].isin(chosen or [])]
    if shown.empty:
        st.html("<p class='fq'>No findings of the kinds chosen above.</p>")
    else:
        st.html(webview.findings_list(shown, group_by))


@st.fragment  # turning a page redraws only the sheet
def record_panel(key, record, findings):
    with st.container(horizontal=True, key="sheet_page"):
        page = st.segmented_control("Page", markup.form_pages(record), required=True, key=f"page_of_{key}",
                                    default=markup.first_page(record, findings))
        st.html("<p class='fq fq-key'>What FermentIQ read in the PDF, marked like a reviewer's copy. "
                "Empty pages are left out.</p>")
    st.html(markup.record_page(record, findings, page))


def chart_panel(column, title, name, kin, note, alt):
    """One on-screen chart under its title, or why there is none. name: as in charts.ALL_CHARTS."""
    drawn = name in charts_for(kin)
    column.html(f"<div class='fq fq-chart'><h2>{title}</h2>"
                f"<p class='fq-key'>{note if drawn else NO_CHART[name]}</p></div>")
    if drawn:
        column.altair_chart(LIVE_CHARTS[name](kin), width="stretch", theme=None, alt=alt)


def growth_panel(findings, kin):
    mu, fit = kin["mu_max"], kin["logistic"]
    hollow = ("" if (kin["table"]["od_flag"] == "").all() else " Hollow dots were read too close to the instrument's "
              "limit" + (", so they are left out." if fit else " and are probably too low."))
    a, b = st.columns(2, gap="large")
    chart_panel(a, "Growth curve", "growth_curve", kin,
                f"OD600 over time{', with the logistic fit' if fit else ''}.{hollow}",
                "OD600 over time" + " with the logistic fit" * bool(fit))
    drawn = "specific_growth_rate" in charts_for(kin)  # without it, the first panel has said why
    if drawn:
        chart_panel(b, "Where the growth rate comes from", "specific_growth_rate", kin,
                    "On a log scale, exponential growth is a straight line. "
                    + ("Its steepest stretch gives μmax." if mu else
                       f"No stretch of {MIN_SAMPLES} or more samples is straight and steep enough to give μmax."),
                    "ln OD600 over time" + " with the line that gives the growth rate" * bool(mu))
    (a if drawn else b).html(webview.observations(findings, kin))
    if len(kin["rates"]):
        b.html(webview.rates_table(kin["rates"]))
    st.html(webview.sample_table(kin["table"]))


def process_panel(kin):
    a, b = st.columns(2, gap="large")
    chart_panel(a, "pH during the run", "ph", kin, ph_comparison(kin["table"]),
                "pH from the bioreactor probe and the bench meter over time")
    chart_panel(b, "Pellet weight against OD600", "pellet_vs_od", kin,
                "If the pellets measured cells, the dots would climb from left to right.",
                "Wet pellet weight against OD600 for each sample")
