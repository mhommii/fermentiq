"""The app's own HTML pieces: verdict, findings list, tables and the index of checks, with their styles.

Every function returns a string for st.html. Text that can come from a PDF goes through e() (html.escape).
Two looks carry meaning on every page:
  * paper: words and numbers that are written in the batch record, in a typed serif on a light background. A wrong
    number is struck through with one line and stays readable, the way a paper record is corrected.
  * plain text on the dark page: what FermentIQ worked out.
"""

import re
from html import escape
from math import isnan

from .checks import CHECK_TABLES, is_correction
from .guidance import how_to_fix
from .html_report import ISSUE_NAMES, SEVERITY_LABELS, SEVERITY_MEANINGS
from .report import interpretation, key_figures, number, questions_for_review, sample_note, samples_text, verdict

# Checks whose "recorded" text is copied from the record. The others describe what was found ("nothing selected").
QUOTED = {"missing_reading", "pellet_calc", "pellet_negative", "copied_value", "gram_inconsistent",
          "od_not_diluted", "od_near_saturation", "od_corrected_missing", "od_corrected_calc", "od_corrected_na",
          "time_vs_clock", "temp_deviation", "initials_missing", "self_verified", "initials_unknown", "date_format",
          "units_in_value", "inconsistent_terms"}

# The only script the page runs itself; it holds nothing from a record. Streamlit Cloud shows the app inside a page of
# its own, and both of them note every change of address in the browser's history. One press of Back would only
# change the address there, so when that happens the app takes its own step back too.
BACK_BUTTON = """<script>
if (window.parent !== window && !window.backButtonReady) {
  window.backButtonReady = true;
  const view = page => new URLSearchParams(page.location.search).get("view");
  const goBackToo = () => { if (view(window.parent) !== view(window)) history.back(); };
  try {
    window.parent.addEventListener("popstate", () => setTimeout(goBackToo, 100));
  } catch { /* the app stands in a page of another site, which it can't and needn't follow */ }
}
</script>"""

STYLE = """<style>
:root { --fq-paper: #f4f3ef; --fq-paper-ink: #1b2430; --fq-pen: #2456d6; --fq-mint: #3ee6b0; --fq-ink: #e6edf5;
  --fq-ink2: #a9b6c6; --fq-line: #22304a; }

/* page frame */
[data-testid="stMainBlockContainer"] { max-width: 1240px; margin-inline: auto; padding-bottom: 3rem; }
@media (min-width: 641px) {
  [data-testid="stMainBlockContainer"] { padding-inline: 2rem; }
  [data-testid="stHeaderLogoContainer"] { margin-left: max(2rem, calc((100vw - 1240px) / 2 + 2rem)); }
}
button[kind="primary"], button[kind="primary"] p, button[kind="primary"] span { color: #04261b; font-weight: 500; }
[data-testid="stLayoutWrapper"]:has(> .st-key-back_button) { display: none; }  /* a script, nothing to see */
.st-key-landing h1 { font-size: clamp(2.125rem, 1.4rem + 2.1vw, 3.125rem); line-height: 1.08;
  letter-spacing: -0.015em; text-wrap: balance; padding: 0 0 .75rem; }
.st-key-landing .fq-lede { font-size: 1.125rem; line-height: 1.55; color: var(--fq-ink2); max-width: 34em; }
.st-key-picture { min-height: 580px; }
@media (min-width: 901px) { .st-key-pitch { padding-top: 2.5rem; } }
.st-key-filters { row-gap: .5rem; padding-bottom: .75rem; }
/* the tabs stay in view, under the FermentIQ name, and what the Tab key reaches never hides behind them */
[data-testid="stTabs"] [role="tablist"] { position: sticky; top: 3.75rem; z-index: 5; background: #0b1120; }
[data-testid="stMain"] { scroll-padding-top: 7.5rem; }
/* another tab opens at its start, however far down the page is: a panel is only as high as the screen in its first
   instant, so the browser moves the page up to where the tabs are */
[data-testid="stTabs"] [role="tabpanel"] { min-height: calc(100dvh - 15.5rem); animation: fq-open 1ms step-end; }
@keyframes fq-open { from { height: 0; overflow: hidden; } }
@media (max-height: 480px) { [data-testid="stTabs"] [role="tablist"] { position: static; } }  /* a phone on its side */
[data-testid="stPopoverBody"] { width: 22rem; max-width: calc(100vw - 2rem); }  /* stays inside the page's edge */

/* shared */
.fq { color: var(--fq-ink); font-size: 1rem; line-height: 1.5; }
.fq h1, .fq h2, .fq h3, .fq p, .fq ul, .fq ol, .fq dl, .fq dd { margin: 0; padding: 0; }
.fq h2 { font-size: 1.375rem; font-weight: 500; line-height: 1.25; }
.fq h3 { font-size: 1.0625rem; font-weight: 500; line-height: 1.4; }
.fq a { color: var(--fq-mint); }
.fq-sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
/* severity has a shape as well as a color: critical diamond, major disc, minor ring */
.fq-mark { display: inline-block; width: .625rem; height: .625rem; flex: none; border-radius: 50%;
  background: var(--fq-mint); }
.fq-mark.critical { background: #d03b3b; border-radius: 1px; transform: rotate(45deg); }
.fq-mark.major { background: #ec835a; }
.fq-mark.minor { background: none; border: 2px solid #fab219; }
.fq-paper { display: inline-block; background: var(--fq-paper); color: var(--fq-paper-ink); padding: 0 .45em;
  border-radius: 2px; font-family: "Times New Roman", "Liberation Serif", Tinos, serif; font-size: 1.0625rem;
  line-height: 1.5; overflow-wrap: anywhere; }
.fq-struck { text-decoration: line-through 1.5px var(--fq-pen); }
.fq span:has(+ .be) { margin-right: .4em; }
.fq .be { color: var(--fq-ink2); margin-right: .25em; }
.fq .right { color: var(--fq-mint); font-weight: 500; }
.fq-struck, .fq .be, .fq .right { white-space: nowrap; }  /* a number stays beside its unit */

/* several files: one line each, with the result beside the name */
.st-key-which_record { padding-bottom: 1rem; }
.st-key-which_record [role="radiogroup"] { width: 100%; flex-wrap: nowrap; align-items: stretch; gap: 0;
  max-height: 16.5rem; overflow-y: auto; border-bottom: 1px solid var(--fq-line); }
.st-key-which_record [role="radiogroup"] > div { display: grid; flex: none; column-gap: 1.5rem; align-items: center;
  grid-template-columns: minmax(0, 24rem) minmax(0, 1fr); padding: .45rem 0; position: relative;
  border-top: 1px solid var(--fq-line); }
.st-key-which_record label[data-testid="stRadioOption"]::after { content: ""; position: absolute; inset: 0;
  cursor: pointer; }  /* the whole line can be pressed */
.st-key-which_record [data-testid="stRadioCaption"] { margin: 0; padding: 0; }
.st-key-which_record [data-testid="stRadioCaption"] * { opacity: 1; font-size: 1rem; }
.st-key-which_record [data-testid="stRadioCaption"] p { color: var(--fq-ink2); }
.st-key-which_record [data-testid="stRadioCaption"] strong { color: var(--fq-ink); font-weight: 500; }

/* top of a review */
.st-key-review_top > :first-child { flex: 1 1 20rem; min-width: 0; }
.fq-title h1 { font-size: 2.25rem; font-weight: 700; line-height: 1.15; letter-spacing: -0.01em; }
.fq-title p { color: var(--fq-ink2); margin-top: .3rem; overflow-wrap: anywhere; }
.fq-result { display: grid; grid-template-columns: 5fr 6fr; gap: 2.5rem; align-items: end; padding: .5rem 0 1.5rem; }
.fq h2.fq-call { font-size: 1.875rem; font-weight: 700; display: flex; align-items: center; gap: .8rem; }
.fq-call .fq-mark { width: 1rem; height: 1rem; }
.fq-call .fq-mark.critical { margin: 0 .1rem 0 .2rem; }
.fq-result p { color: var(--fq-ink2); margin-top: .4rem; max-width: 32em; }
/* names, values and notes share three rows, so the values stay level when a name needs two lines */
.fq-figures { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); column-gap: 1.5rem; }
.fq-figures > div { display: grid; grid-row: span 3; grid-template-rows: subgrid; }
.fq-figures dt { align-self: end; }
.fq-figures dt, .fq-figures .note { color: var(--fq-ink2); font-size: .9375rem; font-weight: 400; }
.fq-figures .value { font-size: 1.875rem; font-weight: 500; line-height: 1.25; white-space: nowrap; }

/* findings: entries on the left, the reason and the fix on the right */
.fq-group + .fq-group { margin-top: 2.5rem; }
.fq-group > header { display: flex; align-items: baseline; gap: .6rem; padding-bottom: .6rem; }
.fq-group > header span:last-child { color: var(--fq-ink2); }
.fq-issue { display: grid; grid-template-columns: 1fr 1fr; gap: .5rem 3rem; border-top: 1px solid var(--fq-line);
  padding: 1rem 0 1.1rem; }
.fq-issue h3 span { color: var(--fq-ink2); font-weight: 400; font-size: .9375rem; margin-left: .6rem; }
.fq-issue h3 .fq-mark { margin: 0 .45rem 0 0; }
.fq-entries { list-style: none; }
.fq-entries li { display: grid; grid-template-columns: 4rem 6.25rem minmax(0, 1fr); margin: 0; padding: .4rem 0 0;
  font-size: 1rem; }
.fq-entries .who { font-weight: 500; overflow-wrap: anywhere; }
.fq-entries .page, .fq-entries .why, .fq-advice .why { color: var(--fq-ink2); }
.fq-entries .why { display: block; margin-top: .1rem; }
.fq-entries .values, .fq-advice { overflow-wrap: anywhere; }
.fq-advice p + p { margin-top: .4rem; }
.fq-advice b { font-weight: 500; color: var(--fq-mint); }

/* the charts stand side by side, so their texts take the same room: more lines on a narrower page */
@media (min-width: 641px) { .fq-chart { min-height: 5.6rem; } }
@media (min-width: 641px) and (max-width: 1020px) { .fq-chart { min-height: 6.8rem; } }
@media (min-width: 641px) and (max-width: 830px) { .fq-chart { min-height: 8.6rem; } }

/* lists and number tables */
.fq-list { max-width: 44em; }
.fq h2 + ul, .fq h2 + ol, .fq h2 + .fq-scroll { margin-top: .75rem; }
.fq .fq-list li { margin: 0 0 .7em 1.25em; padding-left: .25em; font-size: 1rem; }
.fq-scroll { overflow-x: auto; position: relative; }  /* so that text for screen readers scrolls with it */
.fq table { border-collapse: collapse; width: 100%; margin: 0; border: 0; font-variant-numeric: tabular-nums;
  font-size: 1rem; }
.fq th, .fq td { border: 0; text-align: left; font-weight: 400; white-space: nowrap; }
.fq th { color: var(--fq-ink2); font-size: .9375rem; padding: 0 1.25rem .4rem 0; }
.fq td { border-top: 1px solid var(--fq-line); padding: .4rem 1.25rem .4rem 0; }
.fq .r { text-align: right; }
.fq td:last-child { color: var(--fq-ink2); }
.fq td:last-child, .fq th:last-child { width: 34%; padding-right: 0; }

/* rest of the landing page */
.fq-key { color: var(--fq-ink2); margin-top: .35rem !important; }
.fq-legend { list-style: none; display: flex; flex-wrap: wrap; gap: .1rem 1.75rem; }
.fq-legend li { margin: 0; font-size: 1rem; }
.fq-legend .fq-mark { margin-right: .5em; }
.fq-checks { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 2rem 2.5rem; margin-top: 1.5rem; }
.fq-checks h3 { border-bottom: 1px solid var(--fq-line); padding-bottom: .45rem; margin-bottom: .4rem; }
.fq-checks ul { list-style: none; }
.fq-checks li { display: flex; justify-content: space-between; gap: .75rem; padding: .22rem 0; margin: 0;
  color: var(--fq-ink2); font-size: 1rem; }
.fq-checks li.hit { color: var(--fq-ink); }
.fq-checks .marks { display: inline-flex; gap: .4rem; align-items: center; height: 1.5rem; flex: none; }
.fq-two { display: grid; grid-template-columns: 1fr 1fr; gap: 1.5rem 3rem; }
.fq-two p { color: var(--fq-ink2); margin-top: .4rem; max-width: 36em; }
.fq-foot { border-top: 1px solid var(--fq-line); padding-top: 1.25rem; color: var(--fq-ink2); }

@media (max-width: 900px) {
  .fq-result { grid-template-columns: 1fr; gap: 1.25rem; }
  .fq-checks { grid-template-columns: 1fr 1fr; }
  .fq-issue { grid-template-columns: 1fr; }
}
@media (max-width: 640px) {
  /* a review: what needs attention shows on the first screen */
  .fq-title h1 { font-size: 1.75rem; }
  .fq-title p, .fq-result p { font-size: .9375rem; line-height: 1.4; }
  [data-testid="stTabs"] [role="tablist"] { gap: .5rem; }  /* so that all of them fit */
  .st-key-actions { gap: .5rem; }  /* three buttons in one row: two of them do without their picture */
  .st-key-actions button { padding-inline: .7rem; }
  .st-key-actions button[kind="secondary"] [data-has-shortcut] > span:first-child { display: none; }
  .fq-result { padding: 0 0 .25rem; }
  .fq h2.fq-call { font-size: 1.5rem; }
  .fq-wide { display: none; }
  [data-testid="stTabs"] [role="tabpanel"] { min-height: calc(100dvh - 19rem); }  /* the footer is higher here */
  .st-key-which_record { padding-bottom: 0; }
  .st-key-which_record [role="radiogroup"] { max-height: 18rem; }
  .st-key-which_record [role="radiogroup"] > div { grid-template-columns: minmax(0, 1fr); }
  .st-key-which_record [data-testid="stRadioCaption"] { padding-left: 1.5rem; }
  .fq-figures { column-gap: .9rem; }
  .fq-figures .value { font-size: 1.375rem; }
  .fq-figures dt, .fq-figures .note { font-size: .875rem; line-height: 1.35; }
  .st-key-picture { margin-top: -2rem; min-height: 540px; }
  .fq-entries li { grid-template-columns: 4rem minmax(0, 1fr); }
  .fq-entries .values { grid-column: 1 / -1; margin-top: .15rem; }
  .fq-checks, .fq-two { grid-template-columns: 1fr; }
}

/* on paper: dark on white, without what can only be pressed */
@media print {
  :root { --fq-paper: #efeee8; --fq-mint: #0b6b4f; --fq-ink: #111; --fq-ink2: #444; --fq-line: #bbb; }
  html, body, .stApp, [data-testid="stTabs"] [role="tablist"] { background: #fff !important; color: #111 !important; }
  [data-testid="stHeader"], .st-key-actions, .st-key-filters, .st-key-picture, [role="tablist"],
    [data-testid="stFileUploader"], .st-key-try_sample, .st-key-submit { display: none !important; }
  .fq-mark, .fq-paper, .stVegaLiteChart { print-color-adjust: exact; -webkit-print-color-adjust: exact; }
  .stVegaLiteChart { background: #0b1120; }
  [data-testid="stTabs"] [role="tabpanel"], .fq-chart { min-height: 0; }
  .fq-issue, .fq-entries li, .fq tr { break-inside: avoid; }
  .fq h2, .fq-group > header { break-after: avoid; }
}
</style>"""


def e(value):
    return escape(str(value))


def mark(severity):
    return f"<span class='fq-mark {e(severity or '')}'></span>"


def sample_short(sample):
    """'1, 2, 3, 5' -> 'S1–S3, S5'; run-wide findings -> 'Run', the first page -> 'Record'."""
    text = str(sample)
    if not re.fullmatch(r"\d+(, \d+)*", text):
        return {"all": "Run", "-": "Record"}.get(text, text)
    return samples_text(text.split(", "))


def pages(text):
    text = str(text)
    return f"page{'' if text.isdigit() else 's'} {text}"


# ---------- top of a review ----------

def species(name):
    """The species in italics, the way biologists write it: 'E. coli K-12' -> <i>E. coli</i> K-12."""
    match = re.match(r"([A-Z](?:\.|[a-z]+) [a-z]+)(.*)", name, re.S)
    return f"<i>{e(match[1])}</i>{e(match[2])}" if match else e(name)


def report_title(title, file_name, samples, minutes):
    """title: (organism, equipment, group, run date), from html_report.run_title. minutes: NaN if not known."""
    organism, equipment, group, run_date = title
    equipment = " ".join(w.capitalize() if w.isupper() and len(w) > 4 else w for w in equipment.split())
    heading = ", ".join(part for part in (group, run_date) if part) or "Batch record"
    size = f"{samples} sample{'s' * (samples != 1)}" + ("" if isnan(minutes) else f" over {minutes:.0f} minutes")
    run = species(organism) + (f" in a {e(equipment)}" if equipment else "")
    return f"<div class='fq fq-title'><h1>{e(heading)}</h1><p>{run}, {size}. File: {e(file_name)}</p></div>"


def problem_title(file_name):
    return f"<div class='fq fq-title'><h1>This file couldn't be checked</h1><p>{e(file_name)}</p></div>"


def result_panel(findings, kin):
    """The overall verdict and the three key numbers."""
    _, label, severity, reason = verdict(findings)
    names = ("Growth rate, μmax", "Doubling time", "Maximum OD600")
    # on a phone each name and note gets one line, so ", μmax" and ", R² 0.991" are left out there
    short = lambda text: re.sub("(, (?:μmax|R² .*))$", r"<span class='fq-wide'>\1</span>", text)
    cells = "".join(f"<div><dt>{short(name)}</dt><dd class='value'>{value}</dd>"
                    f"<dd class='note'>{short(note)}</dd></div>" for name, (value, note) in zip(names, key_figures(kin)))
    return (f"<section class='fq fq-result'><div><h2 class='fq-call'>{mark(severity)}{e(label)}</h2>"
            f"<p>{e(reason)}</p></div><dl class='fq-figures'>{cells}</dl></section>")


# ---------- findings ----------

def recorded_and_expected(row):
    """What the record says and what it should be."""
    recorded, corrected = str(row["recorded"]), is_correction(row)
    if row["check"] in QUOTED and recorded != "blank":
        recorded = f"<span class='fq-paper{' fq-struck' if corrected else ''}'>{e(recorded)}</span>"
    else:
        recorded = f"<span>{e(recorded)}</span>"
    # a wrong number is struck through with the right one beside it, so "should be" is only read aloud
    should_be, right = ("be fq-sr", "right") if corrected else ("be", "")
    return (f"{recorded} <span class='{should_be}'>should be</span> "
            f"<span class='{right}'>{e(row['expected'])}</span>")


def _entry(row, why):
    """Where a finding is, what the record says and what it should be. why: also give the reason."""
    reason = f"<span class='why'>{e(row['message'])}</span>" if why else ""
    return (f"<li><span class='who'>{e(sample_short(row['sample']))}</span> "
            f"<span class='page'>{e(pages(row['page']))}</span> "
            f"<span class='values'>{recorded_and_expected(row)}{reason}</span></li>")


def _issue(rows, name_severity):
    """One problem: every sample it was found in, then why it matters and the fix, each said once."""
    check, severity = rows["check"].iloc[0], str(rows["severity"].iloc[0])
    one_reason = rows["message"].nunique() == 1
    label = f"<span>{mark(severity)}{SEVERITY_LABELS[severity]}</span>" if name_severity else ""
    reason = f"<p class='why'>{e(rows['message'].iloc[0])}</p>" if one_reason else ""
    entries = "".join(_entry(row, why=not one_reason) for _, row in rows.iterrows())
    return (f"<article class='fq-issue'><div><h3>{e(ISSUE_NAMES.get(check, check))}{label}</h3>"
            f"<ul class='fq-entries'>{entries}</ul></div>"
            f"<div class='fq-advice'>{reason}<p><b>How to fix</b> {e(how_to_fix(check))}</p></div></article>")


def findings_list(shown, group_by="Severity"):
    """The findings under one heading per severity, page or sample. An issue in several samples is one entry."""
    if group_by == "Severity":
        groups = [(f"{mark(key)}<h2>{label}</h2>", shown[shown["severity"] == key], SEVERITY_MEANINGS[key])
                  for key, label in SEVERITY_LABELS.items()]
    else:
        # what is on page 4 stays together; findings about several pages (or samples) come last, under one heading
        where = shown[group_by.lower()].astype(str)
        single = sorted({w for w in where if w.isdigit()}, key=int)
        rest = "Several pages" if group_by == "Page" else "Several samples or the whole run"
        groups = [(f"<h2>{group_by} {w}</h2>", shown[where == w], "") for w in single]
        groups.append((f"<h2>{rest}</h2>", shown[~where.isin(single)], ""))
    parts = []
    for heading, rows, meaning in groups:
        if len(rows):
            count = f"{len(rows)} finding{'s' if len(rows) != 1 else ''}"
            if meaning:  # on a phone it takes the whole line: the count is on the filter right above
                count = f"<span class='fq-wide'>{count}: </span>{meaning}"
            issues = "".join(_issue(issue, group_by != "Severity") for _, issue in rows.groupby("check", sort=False))
            parts.append(f"<section class='fq-group'><header>{heading}<span>{count}</span></header>{issues}</section>")
    return f"<div class='fq'>{''.join(parts)}</div>"


# ---------- lists and tables ----------

def _items(lines):
    """'- item' or '1. item' lines from report.py as list items (same split as the full report)."""
    items = (line.lstrip("-0123456789. ").strip() for line in lines.splitlines())
    return "".join(f"<li>{e(item)}</li>" for item in items if item)


def questions(findings, df):
    text = questions_for_review(findings, df)
    body = (f"<p class='fq-key'>{e(text)}</p>" if text.startswith("None")
            else f"<ol class='fq-list'>{_items(text)}</ol>")
    return f"<div class='fq'><h2>Questions to settle with the team</h2>{body}</div>"


def observations(findings, kin):
    return (f"<div class='fq'><h2>What the run shows</h2>"
            f"<ul class='fq-list'>{_items(interpretation(findings, kin))}</ul></div>")


def _table(title, heads, rows):
    """heads: (name, right-aligned?) per column; rows: the text of each cell."""
    def line(tag, texts):
        cells = (f"<{tag}{' class=r' if right else ''}>{e(text)}</{tag}>" for text, (_, right) in zip(texts, heads))
        return f"<tr>{''.join(cells)}</tr>"
    return (f"<div class='fq'><h2>{e(title)}</h2>"
            f"<div class='fq-scroll' tabindex='0' role='region' aria-label='{e(title)}'><table>"
            f"<thead>{line('th', [name for name, _ in heads])}</thead>"
            f"<tbody>{''.join(line('td', row) for row in rows)}</tbody></table></div></div>")


def sample_table(df):
    heads = [("Sample", False), ("Time (min)", True), ("OD600", True), ("pH probe", True), ("pH meter", True),
             ("Wet pellet (mg)", True), ("Note", False)]
    return _table("Sample data", heads, [
        (f"S{r['sample']}", number(r["t_min"], 0), number(r["od600"], 3), number(r["ph_probe"], 2),
         number(r["ph_meter"], 2), number(r["pellet_recomputed_g"] * 1000, 1), sample_note(r))
        for _, r in df.iterrows()])


def rates_table(rates):
    heads = [("Interval", False), ("μ (h⁻¹)", True), ("pH at end", True), ("Phase", False)]
    return _table("Growth rate between samples", heads, [
        (f"S{r['from_sample']} to S{r['to_sample']}", number(r["mu_per_h"], 2), number(r["ph_probe_end"], 2),
         r["phase"].capitalize() or "–") for _, r in rates.iterrows()])


# ---------- landing page ----------

TABLE_NAMES = {"process": "Process table", "pellet": "Pellet and Gram stain table", "od": "OD600 table",
               "": "Across the record"}


def checks_index(found):
    """Every check the app runs, under the part of the form it reads.

    found: check -> (severity, how many) in the sample record, drawn as one mark per finding.
    """
    groups = {key: [] for key in TABLE_NAMES}
    for check, name in ISSUE_NAMES.items():
        tables = CHECK_TABLES.get(check, ())
        groups[tables[0] if len(tables) == 1 and tables[0] in groups else ""].append((check, name))
    columns = []
    for key, title in TABLE_NAMES.items():
        items = []
        for check, name in groups[key]:
            severity, count = found.get(check, ("", 0))
            marks = (f"<span class='marks'>{mark(severity) * count}"
                     f"<span class='fq-sr'>{count} {severity} in the sample</span></span>") if count else ""
            items.append(f"<li class='{'hit' if count else ''}'><span>{e(name)}</span>{marks}</li>")
        columns.append(f"<div><h3>{title}</h3><ul>{''.join(items)}</ul></div>")
    key = ("<p class='fq-key'>Each mark is a problem found in the sample record.</p><ul class='fq-key fq-legend'>"
           + "".join(f"<li>{mark(severity)}{label}: {SEVERITY_MEANINGS[severity]}</li>"
                     for severity, label in SEVERITY_LABELS.items()) + "</ul>") if found else ""
    return (f"<section class='fq'><h2>{len(ISSUE_NAMES)} checks on every record</h2>{key}"
            f"<div class='fq-checks'>{''.join(columns)}</div></section>")
