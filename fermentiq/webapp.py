"""The pages of the FermentIQ web app: the landing page with the upload box, and the review of a record.

Privacy: uploads are analyzed in memory for this browser session only. Nothing from the
file is saved to disk, logged, or shared between visitors. Every upload goes through
fermentiq/safe_parse.py (real-PDF check, page limit, time limit).

Which page is open is part of the web address (?view=sample, ?view=upload), so the browser's Back button returns
to the landing page and the sample review has a link of its own.
"""

import os
from pathlib import Path

import pandas as pd
import streamlit as st

from . import about, webview
from .charts import ALL_CHARTS, render_png
from .checks import run_checks
from .exports import build_chart_zip, build_excel, build_pdf
from .guidance import how_to_fix
from .hero import hero_html, picture_facts
from .html_report import ISSUE_NAMES, SEVERITY_LABELS, build_html_report, run_title, sample_label
from .kinetics import analyze
from .parse_record import RecordError
from .report import interpretation, md_escape, md_list, questions_for_review, run_id, sort_by_sample, verdict
from .safe_parse import MAX_PAGES, UNREADABLE, UploadRejected, parse_upload
from .settings import GRAM_TYPES, AnalysisSettings
from .style import DEFAULT_THEME, THEMES

# anonymized public demo record (FERMENTIQ_SAMPLE_PDF lets tests point elsewhere)
SAMPLE_PDF = Path(os.environ.get("FERMENTIQ_SAMPLE_PDF",
                                 Path(__file__).parents[1] / "samples" / "sample_batch_record.pdf"))
SAMPLE_NAME = "Sample batch record (anonymized)"
WORDMARK = Path(__file__).parents[1] / "static" / "wordmark.svg"
REPORT_HEIGHT = 1600  # px; the embedded full report scrolls inside this frame
DEFAULTS = AnalysisSettings()
EDITABLE = ("organism", "gram_type", "pellet_volume_ml", "temp_setpoint_c", "temp_tolerance_c", "od_linear_limit",
            "od_warning_level", "ph_offset_tolerance")  # the settings a visitor can change
CHOICES = {"theme": DEFAULT_THEME, **{f"set_{name}": getattr(DEFAULTS, name) for name in EDITABLE}}
SEVERITY_ICONS = {"critical": ":material/error:", "major": ":material/warning:", "minor": ":material/info:"}
state = st.session_state  # Streamlit keeps a separate one for every visitor


def main(code_stamp):
    state.setdefault("analyses", {})  # (file key, settings) -> analysis, for this browser session only
    state.setdefault("records", {})  # file key -> parsed record, so changing a setting doesn't re-read the PDF
    state.setdefault("submitted", [])  # (file id, name, bytes) the visitor submitted; memory only, this session only
    for name, start in CHOICES.items():  # set here, not by the menu, so they survive while the menu isn't on the page
        state[name] = state.get(name, start)
    st.html(webview.STYLE)
    st.logo(str(WORDMARK), size="large")

    view = st.query_params.get("view")
    if view != "upload":
        state.submitted = []  # the visitor left their review: forget the files
    sources = [("sample", SAMPLE_NAME, None)] if view == "sample" and SAMPLE_PDF.exists() else list(state.submitted)
    live = {key for key, _, _ in sources}  # and what was read from them
    for store in (state.records, state.analyses):
        for key in [k for k in store if (k[0] if isinstance(k, tuple) else k) not in live]:
            del store[key]

    if sources:
        st.empty()  # takes the landing page's place, so it is gone at once instead of when the review is ready
        current, settings, downloads = side_menu(sources)
        review_page(current, settings, downloads, code_stamp)
    else:
        with st.container(key="landing"):
            landing_page(code_stamp)


# ---------- what the buttons do ----------

def numbered(names):
    """Files with the same name get a number, so each can be picked in the menu: a.pdf, a.pdf (2)."""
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
    """Check one record: {"record", "findings", "kin"} or {"error"}. Kept for this session only."""
    if (key, settings) not in state.analyses:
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
        state.analyses[(key, settings)] = result
    return state.analyses[(key, settings)]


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
        uploads = st.file_uploader("Your batch record PDF", type="pdf", accept_multiple_files=True,
                                   key="landing_uploads")
        if uploads:
            label = "Check this record" if len(uploads) == 1 else f"Check these {len(uploads)} records"
            st.button(label, type="primary", key="submit", on_click=check_uploads, width="stretch")
        if SAMPLE_PDF.exists():
            st.button("Try the sample record", type="secondary" if uploads else "primary", key="try_sample",
                      on_click=open_sample, width="stretch")
        st.caption(":material/lock: Your file is read in memory for this visit only. It is never saved or logged.")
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


def settings_menu():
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


def side_menu(sources):
    """Theme, settings and downloads. Returns the chosen record, the settings and the place for the downloads."""
    with st.sidebar:
        current = sources[0]
        if len(sources) > 1:
            names = [name for _, name, _ in sources]
            current = sources[names.index(st.selectbox("Report for", names))]
        st.radio("Report theme", list(THEMES), key="theme", format_func=lambda k: THEMES[k].label,
                 captions=[t.description for t in THEMES.values()])
        with st.expander("Advanced settings"):
            settings_menu()
        downloads = st.container()  # filled in once the record has been checked
        st.divider()
        st.caption(":material/lock: Files are analyzed in memory and never stored.")
        st.markdown(f"Built by **{about.AUTHOR}**  \n[GitHub]({about.GITHUB_URL}) · [LinkedIn]({about.LINKEDIN_URL})")
    return current, chosen_settings(), downloads


def report_header():
    title, action = st.columns([4, 1.3], vertical_alignment="bottom")
    title.title("Batch Record Review")
    action.button("Check another record", icon=":material/upload_file:", key="check_another",
                  on_click=check_another, width="stretch")


def review_page(current, settings, downloads, code_stamp):
    report_header()
    key, name, data = current
    if key in state.records or (key, settings) in state.analyses:
        page = st.container()  # already read: update in place, so the open tab stays open
        result = analyse(key, name, data, settings, code_stamp)
    else:
        slot = st.empty()  # a new file: its progress takes the place of whatever was on the page
        with slot.status("Checking the record", expanded=True):
            result = analyse(key, name, data, settings, code_stamp, step=st.write)
        page = slot.container()
    if "error" in result:
        page.error(f"**{md_escape(name)}** couldn't be checked. {md_escape(result['error'])}")
        return
    with downloads:
        download_buttons(result, state.theme)
    with page:
        show_report(name, result, state.theme)


def download_buttons(result, theme_key):
    record, findings, kin = result["record"], result["findings"], result["kin"]
    name = run_id(record)
    st.divider()
    st.subheader("Download")
    st.download_button("Report (HTML)", lambda: build_html_report(record, findings, kin, theme_key),
                       file_name=f"{name}_report.html", mime="text/html", icon=":material/language:",
                       width="stretch")
    st.download_button("Report (PDF)", lambda: build_pdf(record, findings, kin, theme_key),
                       file_name=f"{name}_report.pdf", mime="application/pdf",
                       icon=":material/picture_as_pdf:", width="stretch")
    st.download_button("Data (Excel)", lambda: build_excel(record, findings, kin),
                       file_name=f"{name}_data.xlsx", icon=":material/table_view:", width="stretch",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.download_button("Charts (PNG, zip)", lambda: build_chart_zip(kin, theme_key),
                       file_name=f"{name}_charts.zip", mime="application/zip", icon=":material/image:",
                       width="stretch")


def finding_card(row, show_severity):
    """One finding as a small card: what, where, recorded vs expected, why it matters, how to fix.

    Text from the PDF (recorded and expected values, messages that quote them) goes through md_escape.
    """
    with st.container(border=True):
        parts = [ISSUE_NAMES.get(row["check"], row["check"]), sample_label(row["sample"]), f"page {row['page']}"]
        if show_severity:
            parts.insert(0, SEVERITY_LABELS[row["severity"]])
        st.markdown(f"{SEVERITY_ICONS[row['severity']]} **{md_escape(' · '.join(parts))}**")
        st.markdown(f"Recorded **{md_escape(row['recorded'])}** → expected **{md_escape(row['expected'])}**  \n"
                    f"{md_escape(row['message'])}")
        st.markdown(f":material/build: **How to fix:** {md_escape(how_to_fix(row['check']))}")


@st.fragment  # a filter click redraws only this list, not the charts and the full report
def findings_panel(findings):
    left, right = st.columns([3, 2])
    chosen = left.pills("Severity", list(SEVERITY_LABELS), selection_mode="multi",
                        default=["critical", "major"], format_func=lambda k: SEVERITY_LABELS[k], key="severities")
    group_by = right.pills("Group by", ["Severity", "Sample"], default="Severity", key="group_by",
                           help="Sample puts every finding for one sample together, so you can "
                                "correct the record page by page.") or "Severity"
    shown = findings[findings["severity"].isin(chosen or [])]
    if group_by == "Sample":
        shown = sort_by_sample(shown, sample_label)
    compact = st.toggle("Compact table", help="One row per finding, for scanning or copying.")
    st.caption(f"{len(shown)} of {len(findings)} findings shown. Page numbers are pages of the uploaded PDF.")
    if compact:
        st.dataframe(pd.DataFrame({
            "Severity": shown["severity"].astype(str).str.capitalize(),
            "Sample": shown["sample"].map(sample_label), "Page": shown["page"],
            "Issue": shown["check"].map(lambda c: ISSUE_NAMES.get(c, c)),
            "Recorded": shown["recorded"].astype(str), "Expected": shown["expected"].astype(str),
            "Why it matters": shown["message"], "How to fix": shown["check"].map(how_to_fix),
        }), hide_index=True, width="stretch")
    else:
        heading = None
        for _, row in shown.iterrows():
            group = (SEVERITY_LABELS[row["severity"]] if group_by == "Severity"
                     else sample_label(row["sample"]))
            if group != heading:
                heading = group
                st.markdown(f"**{md_escape(group)}**")
            finding_card(row, show_severity=group_by == "Sample")


def show_report(name, result, theme_key):
    record, findings, kin = result["record"], result["findings"], result["kin"]
    df, mu, fit = kin["table"], kin["mu_max"], kin["logistic"]
    organism, equipment, group, run_date = run_title(record, kin)
    organism, equipment, group, run_date, name = map(md_escape, (organism, equipment, group, run_date, name))
    st.caption(f"{organism} growth in {equipment} · {group} · {run_date} · {len(df)} samples · "
               f"{df['t_min'].max():.0f} min run · {name}")

    summary, findings_tab, kinetics_tab, process_tab, full_tab = st.tabs(
        ["Summary", "Findings", "Growth kinetics", "Process & instruments", "Full report"], key="review_tabs")

    with summary:
        verdict_key, verdict_label, _, verdict_reason = verdict(findings)
        banner = {"needs_review": (st.error, ":material/error:"),
                  "pass_with_comments": (st.warning, ":material/rate_review:"),
                  "pass": (st.success, ":material/check_circle:")}
        show, icon = banner[verdict_key]
        show(f"**{verdict_label}**  \n{verdict_reason}", icon=icon)
        counts = findings["severity"].value_counts()
        c = st.columns(4)
        c[0].metric("Max specific growth rate", f"{mu['mu_max_per_h']:.2f} h⁻¹", border=True,
                    help=f"Samples {mu['first_sample']}–{mu['last_sample']}, R² {mu['r2']:.3f}")
        c[1].metric("Doubling time", f"{mu['doubling_time_min']:.0f} min", border=True, help="ln 2 / μmax")
        c[2].metric("Maximum OD600", f"{fit['K_od']:.2f}", border=True, help=f"Logistic fit, R² {fit['r2']:.3f}")
        c[3].metric("Findings", " / ".join(str(counts.get(k, 0)) for k in SEVERITY_LABELS), border=True,
                    help="Critical / major / minor")
        left, right = st.columns(2)
        with left:
            st.subheader("Key observations")
            st.markdown(md_list(interpretation(findings, kin)))
        with right:
            st.subheader("Questions for review")
            st.markdown(md_list(questions_for_review(findings, df), numbered=True))

    with findings_tab:
        findings_panel(findings)

    with kinetics_tab:
        for chart in ("growth_curve", "specific_growth_rate"):
            st.image(render_png(ALL_CHARTS[chart], kin, theme_key), width="stretch")
        st.subheader("Sample data")
        st.dataframe(pd.DataFrame({
            "Sample": df["sample"].map(lambda s: f"S{s}"), "Time (min)": df["t_min"].round(0),
            "OD600": df["od600"].round(3), "pH probe": df["ph_probe"], "pH meter": df["ph_meter"],
            "Wet pellet (mg)": (df["pellet_recomputed_g"] * 1000).round(1), "Note": df["od_flag"].str.capitalize(),
        }), hide_index=True, width="stretch")
        st.subheader("Growth rate between samples")
        rates = kin["rates"]
        st.dataframe(pd.DataFrame({
            "From": rates["from_sample"].map(lambda s: f"S{s}"), "To": rates["to_sample"].map(lambda s: f"S{s}"),
            "μ (h⁻¹)": rates["mu_per_h"].round(2), "pH at end": rates["ph_probe_end"],
            "Phase": rates["phase"].str.capitalize(),
        }), hide_index=True, width="stretch")

    with process_tab:
        for chart in ("ph", "pellet_vs_od"):
            st.image(render_png(ALL_CHARTS[chart], kin, theme_key), width="stretch")

    with full_tab:
        st.caption(f"The downloadable report in the {THEMES[theme_key].label} theme.")
        st.iframe(build_html_report(record, findings, kin, theme_key), height=REPORT_HEIGHT)
