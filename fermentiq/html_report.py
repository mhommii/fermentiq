"""The batch report as one self-contained HTML page (charts embedded), in any Theme.

Open it in any browser; Ctrl+P -> Save as PDF gives a printable copy in the same theme.
"""

import base64
from datetime import datetime
from html import escape
from pathlib import Path

from . import about
from .charts import NO_CHART, charts_for, render_png
from .guidance import how_to_fix
from .report import (interpretation, key_figures, number, questions_for_review, run_date, run_id, run_size, sample_note,
                     verdict)
from .style import get_theme

ISSUE_NAMES = {
    "missing_reading": "Missing or unclear reading",
    "pellet_calc": "Pellet weight calculation",
    "pellet_negative": "Impossible pellet weight",
    "copied_value": "Possible copied value",
    "od_not_diluted": "OD not diluted",
    "od_near_saturation": "OD near instrument limit",
    "od_corrected_calc": "Corrected OD calculation",
    "od_corrected_missing": "Corrected OD missing",
    "od_corrected_na": "Corrected OD recorded as N/A",
    "od_replicate_missing": "OD replicate not measured",
    "time_vs_clock": "Time point vs clock time",
    "time_cross_page": "Time point differs between pages",
    "time_units": "Time point without units",
    "ph_offset": "pH probe vs meter offset",
    "temp_deviation": "Temperature out of range",
    "setpoint_change": "Setpoint changed",
    "pellet_vs_od": "Pellet weight doesn't track OD",
    "gram_inconsistent": "Gram stain inconsistent with organism",
    "gram_selection_missing": "Gram stain Y/N not selected",
    "highlight_selection": "Choice marked by highlighting",
    "initials_missing": "Missing initials",
    "self_verified": "Operator verified own entry",
    "initials_unknown": "Initials not on member list",
    "serial_blank": "Equipment serial number blank",
    "unused_rows": "Unused rows not struck through",
    "date_format": "Date format",
    "units_in_value": "Units inside numeric cells",
    "inconsistent_terms": "Inconsistent terminology",
    "blank_cells": "Blank cells (should be N/A)",
}

SEVERITY_LABELS = {"critical": "Critical", "major": "Major", "minor": "Minor"}
# What each one means, in the words shown to readers. A record with nothing worse than major gets "Pass with comments".
SEVERITY_MEANINGS = {"critical": "a recorded number is wrong", "major": "a gap a reviewer would ask you to correct",
                     "minor": "a style issue to fix next time"}


def run_title(record, kin):
    """What a title is made of: ('E. coli', 'BioFlo 120 BIOREACTOR', 'Group A', '02 Oct 2026')."""
    date = run_date(record)
    try:
        date = datetime.strptime(date, "%d/%m/%y").strftime("%d %b %Y")
    except ValueError:
        pass
    organism = kin["settings"].organism_for(record)
    return organism, record.header.get("equipment", ""), record.header.get("group_id", ""), date


def subtitle(record, kin):
    """One line about the run. A part the record doesn't have is left out."""
    organism, equipment, group, date = run_title(record, kin)
    run = f"{organism} growth in {equipment}" if equipment else f"{organism} growth"
    return " · ".join(part for part in (run, group, date, run_size(kin["table"])) if part)


def sample_label(sample):
    sample = str(sample)
    if sample in ("all", "-"):
        return "Run" if sample == "all" else "Record"
    return ", ".join(f"S{s.strip()}" for s in sample.split(","))


def _css(t):
    return f"""
:root {{
  --surface: {t.surface}; --page: {t.page}; --ink: {t.ink}; --ink-2: {t.ink_secondary};
  --muted: {t.muted}; --line: {t.grid}; --border: {t.border}; --accent: {t.accent}; --pad: {t.table_padding}px;
  color-scheme: {"dark" if t.dark else "light"};
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--page); color: var(--ink);
  font: 14px/1.5 "Segoe UI", system-ui, -apple-system, sans-serif; }}
main {{ max-width: 980px; margin: 32px auto; padding: 0 16px; }}
section, header {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
  padding: 24px 28px; margin-bottom: 16px; }}
h1 {{ font-size: 22px; font-weight: 600; margin: 0 0 4px; }}
h2 {{ font-size: 16px; font-weight: 600; margin: 0 0 16px; }}
h2 .num {{ color: var(--accent); font-weight: 600; margin-right: 8px; }}
h3 {{ font-size: 13px; font-weight: 600; margin: 20px 0 8px; display: flex; align-items: center; gap: 8px; }}
a {{ color: var(--accent); }}
.meta {{ color: var(--ink-2); margin: 0; }}
.meta-small {{ color: var(--muted); font-size: 12px; margin-top: 8px; display: flex;
  justify-content: space-between; flex-wrap: wrap; gap: 8px; }}
.verdict {{ display: flex; align-items: center; gap: 12px; border-left: 6px solid var(--verdict); }}
.verdict .label {{ font-size: 18px; font-weight: 600; }}
.verdict .why {{ color: var(--ink-2); }}
.cards {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }}
.card {{ border: 1px solid var(--border); border-radius: 8px; padding: 14px 16px; }}
.card .label {{ color: var(--ink-2); font-size: 12px; }}
.card .value {{ font-size: 24px; font-weight: 600; margin: 2px 0; }}
.card .sub {{ color: var(--muted); font-size: 12px; }}
.counts {{ list-style: none; padding: 0; margin: 6px 0 0; }}
.counts li {{ display: flex; align-items: center; gap: 8px; font-size: 13px; }}
.counts b {{ min-width: 18px; }}
.dot {{ width: 10px; height: 10px; border-radius: 50%; display: inline-block; flex: none;
  box-shadow: 0 0 0 1px var(--border); }}
table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
th {{ text-align: left; font-weight: 600; color: var(--ink-2); font-size: 12px;
  border-bottom: 1px solid var(--line); padding: 6px 10px 6px 0; }}
td {{ border-bottom: 1px solid var(--line); padding: var(--pad) 10px var(--pad) 0; vertical-align: top; }}
tr:last-child td {{ border-bottom: none; }}
td.sample {{ white-space: nowrap; font-weight: 600; width: 70px; }}
td.issue {{ width: 190px; }}
td.values {{ width: 230px; font-variant-numeric: tabular-nums; }}
.arrow {{ color: var(--muted); margin: 0 4px; }}
.expected {{ color: var(--ink-2); }}
td.why {{ color: var(--ink-2); }}
td.page {{ white-space: nowrap; width: 44px; color: var(--muted); font-variant-numeric: tabular-nums; }}
.fix {{ color: var(--ink); margin-top: 4px; }}
.fix b {{ font-weight: 600; }}
.num-table td, .num-table th {{ font-variant-numeric: tabular-nums; }}
.num-table td.r, .num-table th.r {{ text-align: right; padding-right: 18px; }}
.flag {{ color: var(--muted); font-size: 12px; }}
details summary {{ cursor: pointer; list-style: none; }}
details summary::-webkit-details-marker {{ display: none; }}
details summary h3::after {{ content: "Show"; font-weight: 400; color: var(--muted); font-size: 12px; margin-left: 6px; }}
details[open] summary h3::after {{ content: "Hide"; }}
figure {{ margin: 16px 0; }}
figure img {{ width: 100%; height: auto; display: block; border-radius: 6px; }}
ul.obs, ol.questions {{ margin: 0; padding-left: 20px; }}
ul.obs li, ol.questions li {{ margin-bottom: 6px; }}
.note {{ color: var(--muted); font-size: 12px; margin: 0 0 12px; }}
footer {{ color: var(--muted); font-size: 12px; text-align: center; margin: 8px 0 32px; }}
@media screen and (max-width: 720px) {{  /* phones: a finding is a short block, not a cut-off table row */
  main {{ margin: 12px auto; padding: 0 8px; }}
  section, header {{ padding: 18px 16px; }}
  .cards {{ grid-template-columns: 1fr 1fr; }}
  .findings thead {{ display: none; }}
  .findings, .findings tbody {{ display: block; }}
  .findings tr {{ display: grid; grid-template-columns: auto auto 1fr; gap: 2px 10px; padding: 12px 0;
    border-bottom: 1px solid var(--line); }}
  .findings tr:last-child {{ border-bottom: none; }}
  .findings td {{ display: block; width: auto; border: 0; padding: 0; }}
  .findings td.page::before {{ content: "page "; }}
  .findings td.issue {{ grid-column: 1 / -1; grid-row: 1; font-weight: 600; font-size: 14px; }}
  .findings td.values, .findings td.why {{ grid-column: 1 / -1; }}
  figure, .wide {{ overflow-x: auto; }}
  figure img {{ min-width: 560px; }}  /* swipe sideways: shrunk to a phone's width the axis labels can't be read */
}}
@media print {{
  @page {{ size: A4; margin: 14mm; }}
  * {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}  /* keep the chosen theme on paper */
  body {{ font-size: 11px; }}
  main {{ margin: 0; max-width: none; padding: 0; }}
  section, header {{ margin-bottom: 10px; }}
  table, figure, .card, h3 {{ break-inside: avoid; }}
  details summary h3::after {{ content: ""; }}
}}
"""


def _charts(kin, theme, names):
    """names: (as in charts.ALL_CHARTS, alternative text). A chart without numbers is replaced by the reason."""
    drawn, parts = charts_for(kin), []
    for name, alt in names:
        if name in drawn:
            data = base64.b64encode(render_png(drawn[name], kin, theme)).decode()
            parts.append(f'<figure><img src="data:image/png;base64,{data}" alt="{escape(alt)}"></figure>')
        else:
            parts.append(f"<p class='meta'>{NO_CHART[name]}</p>")
    return "".join(dict.fromkeys(parts))  # both growth charts have the same reason: say it once


def _findings_table(rows):
    first = ~rows["check"].duplicated()  # the same issue in several samples: say how to fix it once
    body = "".join(
        f"<tr><td class='sample'>{escape(sample_label(r['sample']))}</td>"
        f"<td class='page'>{escape(str(r.get('page', '')))}</td>"
        f"<td class='issue'>{escape(ISSUE_NAMES.get(r['check'], r['check']))}</td>"
        f"<td class='values'><span class='recorded'>{escape(str(r['recorded']))}</span>"
        f"<span class='arrow'>→</span><span class='expected'>{escape(str(r['expected']))}</span></td>"
        f"<td class='why'>{escape(str(r['message']))}"
        + (f"<div class='fix'><b>How to fix:</b> {escape(how_to_fix(r['check']))}</div>" if is_first else "")
        + "</td></tr>"
        for is_first, (_, r) in zip(first, rows.iterrows()))
    return ("<table class='findings'><thead><tr><th>Sample</th><th>Page</th><th>Issue</th>"
            "<th>Recorded → Expected</th>"
            f"<th>Why it matters and how to fix</th></tr></thead><tbody>{body}</tbody></table>")


def _findings_section(findings, t):
    parts = []
    for key, label in SEVERITY_LABELS.items():
        rows = findings[findings["severity"] == key]
        if not len(rows):
            continue
        heading = f"<h3><span class='dot' style='background:{t.status[key]}'></span>{label} ({len(rows)})</h3>"
        if key == "minor":
            parts.append(f"<details class='minor'><summary>{heading}</summary>{_findings_table(rows)}</details>")
        else:
            parts.append(heading + _findings_table(rows))
    return "".join(parts) or "<p class='meta'>No issues found.</p>"


def _sample_table(df):
    rows = "".join(
        f"<tr><td>S{r['sample']}</td><td class='r'>{number(r['t_min'], 0)}</td>"
        f"<td class='r'>{number(r['od600'], 3)}</td>"
        f"<td class='r'>{number(r['ph_probe'], 2)}</td><td class='r'>{number(r['ph_meter'], 2)}</td>"
        f"<td class='r'>{number(r['pellet_recomputed_g'] * 1000, 1)}</td>"
        f"<td class='flag'>{escape(sample_note(r))}</td></tr>"
        for _, r in df.iterrows())
    return ("<div class='wide'><table class='num-table'><thead><tr><th>Sample</th><th class='r'>Time (min)</th>"
            "<th class='r'>OD600</th><th class='r'>pH probe</th><th class='r'>pH meter</th>"
            f"<th class='r'>Wet pellet (mg)</th><th>Note</th></tr></thead><tbody>{rows}</tbody></table></div>")


def _list_items(markdown_lines, tag):
    items = []
    for line in markdown_lines.splitlines():
        text = line.lstrip("-0123456789. ").strip()
        if text:
            items.append(f"<li>{escape(text)}</li>")
    cls = "obs" if tag == "ul" else "questions"
    return f"<{tag} class='{cls}'>{''.join(items)}</{tag}>"


def write_html_report(record, findings, kin, out_dir="data/private", rid=None, theme=None):
    rid = rid or run_id(record)
    report_dir = Path(out_dir) / "reports" / rid
    report_dir.mkdir(parents=True, exist_ok=True)
    path = report_dir / "report.html"
    path.write_text(build_html_report(record, findings, kin, theme), encoding="utf-8")
    return path


def build_html_report(record, findings, kin, theme=None):
    """The full report page as a string. Nothing is written to disk (used by the upload app)."""
    t = get_theme(theme)
    df, fit = kin["table"], kin["logistic"]
    counts = findings["severity"].value_counts()
    count_items = "".join(
        f"<li><span class='dot' style='background:{t.status[key]}'></span><b>{counts.get(key, 0)}</b>{label}</li>"
        for key, label in SEVERITY_LABELS.items())
    cards = "".join(f'<div class="card"><div class="label">{name}</div><div class="value">{value}</div>'
                    f'<div class="sub">{note}</div></div>' for name, (value, note) in
                    zip(("Maximum specific growth rate", "Doubling time", "Maximum OD600"), key_figures(kin)))
    excluded = ", ".join(f"S{s}" for s in fit["excluded_samples"]) if fit else ""
    _, verdict_label, verdict_color, verdict_reason = verdict(findings)
    verdict_color = t.status[verdict_color] if verdict_color else t.accent

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FermentIQ Batch Review</title>
<style>{_css(t)}</style>
</head>
<body>
<main>
<header>
  <h1>FermentIQ · Batch Record Review</h1>
  <p class="meta">{escape(subtitle(record, kin))}</p>
  <div class="meta-small"><span>Source: {escape(Path(record.source).name)}</span>
    <span>Generated {datetime.now():%d %b %Y, %H:%M} · {escape(t.label)} theme</span></div>
</header>

<section class="verdict" style="--verdict:{verdict_color}">
  <span class="dot" style="background:{verdict_color}; width:14px; height:14px"></span>
  <div><div class="label">{escape(verdict_label)}</div><div class="why">{escape(verdict_reason)}</div></div>
</section>

<section>
  <div class="cards">
    {cards}
    <div class="card"><div class="label">Findings</div><ul class="counts">{count_items}</ul></div>
  </div>
</section>

<section>
  <h2><span class="num">1</span>Data integrity findings</h2>
  <p class="note">Every calculation and entry in the batch record was re-checked. Recorded values are shown
    next to what they should be.</p>
  {_findings_section(findings, t)}
</section>

<section>
  <h2><span class="num">2</span>Growth kinetics</h2>
  <p class="note">Time from clock time. OD600 uses the dilution-corrected value where a sample was diluted.
    {('Excluded from fit: ' + excluded + ' (read near instrument limit).') if excluded else ''}</p>
  {_charts(kin, t, [("growth_curve", "Growth curve"), ("specific_growth_rate", "Specific growth rate")])}
  <h3>Key observations</h3>
  {_list_items(interpretation(findings, kin), "ul")}
  <h3>Sample data</h3>
  {_sample_table(df)}
</section>

<section>
  <h2><span class="num">3</span>Process and instruments</h2>
  {_charts(kin, t, [("ph", "pH during the run"), ("pellet_vs_od", "Pellet weight vs OD600")])}
</section>

<section>
  <h2><span class="num">4</span>Questions for review</h2>
  {_list_items(questions_for_review(findings, df), "ol")}
</section>

<footer>{about.NAME} · {escape(about.TAGLINE.lower())}<br>
  Built by {escape(about.AUTHOR)} · <a href="{about.GITHUB_URL}">GitHub</a> ·
  <a href="{about.LINKEDIN_URL}">LinkedIn</a></footer>
</main>
<script>
  // expand collapsed sections when printing so nothing is hidden on paper
  window.addEventListener("beforeprint", () => document.querySelectorAll("details").forEach(d => d.open = true));
</script>
</body>
</html>
"""
