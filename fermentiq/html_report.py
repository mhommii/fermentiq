"""The report as one web page that needs nothing else: its fonts and charts are inside it.

It is made of the pieces of the app's own page (webview.py), in the order of the PDF. What only helps on paper, a box
to tick for every entry and lines to sign on, shows when the page is printed.
"""

import base64
from functools import cache
from pathlib import Path

from . import about, webview
from .charts import chart_panels, render_png
from .report import SIGN_HERE, checked_on, headline, run_id
from .style import get_theme
from .webview import e

# Every value from a record goes through e(). Should one ever slip through, this keeps it harmless: the page may show
# its own pictures, fonts and styles, and nothing else. No form, no other address, and no script but the one Streamlit
# adds when the app shows the page: it tells how high the page is, and is known by its checksum (see test_webapp.py).
TELLS_ITS_HEIGHT = "sha256-DDFiVuFZGZu7dauH2HVkuyGeSeHw5ZgKt70bMpVHIwk="
POLICY = (f"default-src 'none'; script-src '{TELLS_ITS_HEIGHT}'; img-src data:; font-src data:; "
          "style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'")
WEB_FONTS = Path(__file__).resolve().parents[1] / "static" / "fonts"  # the website's own
FONT_PARTS = {"latin": "", "greek": "unicode-range: U+0370-03FF; ",
              "extra": "unicode-range: U+2070-209F, U+2190-21FF, U+2200-22FF; "}  # as in .streamlit/config.toml

STYLE = webview.PIECES + """
/* the report as a page of its own */
html { background: var(--page); }
body { margin: 0; font-family: FiraSans, sans-serif; }
main { max-width: 66rem; margin: 0 auto; padding: 1.5rem 2rem 2rem; display: grid; gap: 2.25rem; }
main > * { min-width: 0; }
.fq-brand { display: flex; justify-content: space-between; gap: 1rem; margin-bottom: 1.75rem !important; }
.fq-brand b { font-weight: 700; }
.fq-brand span, .fq-small { color: var(--fq-ink2); }
.fq-result { border-top: 1px solid var(--fq-line); padding: 1.5rem 0 0; }
/* titles, texts and charts share their rows, so two charts side by side stand level */
.fq-charts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 2.5rem; margin-top: 1.25rem; }
.fq-charts figure { display: grid; grid-row: span 3; grid-template-rows: subgrid; margin: 0 0 1.75rem; }
.fq-charts img { display: block; width: 100%; height: auto; margin-top: .6rem; }
.fq-charts .fq-key { margin-top: .1rem !important; }
.fq-sign { display: none; }
.fq-small { border-top: 1px solid var(--fq-line); padding-top: 1rem !important; }
@media (max-width: 640px) {
  main { padding: 1rem 1rem 1.5rem; gap: 1.75rem; }
  .fq-charts { grid-template-columns: minmax(0, 1fr); }
}
@media print {
  @page { size: A4; margin: 14mm 16mm; }
  * { print-color-adjust: exact; -webkit-print-color-adjust: exact; }  /* keep the chosen look on paper */
  html { font-size: 11.5px; }
  main { max-width: none; padding: 0; }
  .fq-result { grid-template-columns: 5fr 6fr; gap: 2.5rem; }
  .fq-issue { grid-template-columns: 5fr 4fr; gap: .5rem 2rem; }
  .fq-list { max-width: none; }
  .fq-entries li { position: relative; padding-left: 1.5rem; }
  .fq-entries li::before { content: ""; position: absolute; left: 0; top: .7rem; width: .75rem; height: .75rem;
    border: 1px solid var(--fq-ink2); }  /* to tick once it is corrected */
  .fq-scroll { overflow: visible; }
  .fq-charts figure, .fq-sign { break-inside: avoid; }
  .fq-sign { display: grid; grid-template-columns: 1fr 1fr; gap: 2.5rem; margin: 3rem 0 1.5rem; }
  .fq-sign p { border-top: 1px solid var(--fq-ink2); padding-top: .3rem; color: var(--fq-ink2); }
}
"""


@cache
def _fonts():
    faces = []
    for part, characters in FONT_PARTS.items():
        for weight in (400, 500, 700):
            data = base64.b64encode((WEB_FONTS / f"fira-sans-{part}-{weight}-normal.woff2").read_bytes()).decode()
            faces.append(f"@font-face {{ font-family: FiraSans; font-weight: {weight}; {characters}"
                         f"src: url(data:font/woff2;base64,{data}) format('woff2'); }}\n")
    return "".join(faces)


def _colors(t):
    status = "".join(f" --fq-{severity}: {color};" for severity, color in t.status.items())
    return (f":root {{ color-scheme: {'dark' if t.dark else 'light'}; --page: {t.surface}; --fq-ink: {t.ink}; "
            f"--fq-ink2: {t.ink_secondary}; --fq-accent: {t.pen}; --fq-line: {t.line}; --fq-paper: {t.paper}; "
            f"--fq-paper-ink: {t.paper_ink}; --fq-pen: {t.paper_pen};{status} }}\n")


def _charts(kin, t):
    """Two side by side, each under its title and what it says. Without numbers for a chart, the reason."""
    figures = []
    for title, note, description, plot in chart_panels(kin):
        picture = ""
        if plot:
            data = base64.b64encode(render_png(plot, kin, t, in_report=True)).decode()
            picture = f"<img src='data:image/png;base64,{data}' alt='{e(description)}'>"
        figures.append(f"<figure><h3>{e(title)}</h3><p class='fq-key'>{e(note)}</p>{picture}</figure>")
    return f"<div class='fq fq-charts'>{''.join(figures)}</div>"


def _link(url):
    """A link that can also be read on paper. It opens a page of its own: most sites refuse to show inside another."""
    return f"<a href='{e(url)}' target='_blank' rel='noopener noreferrer'>{e(about.address(url))}</a>"


def build_html_report(record, findings, kin, theme=None):
    """The whole page as a string. Nothing is written to disk."""
    t, title = get_theme(theme), headline(record, kin)
    corrections = webview.findings_list(findings) if len(findings) else ""
    lines = "".join(f"<p>{text}</p>" for text in SIGN_HERE)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{POLICY}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Batch record review: {e(title[0])}</title>
<style>
{_fonts()}{_colors(t)}{STYLE}</style>
</head>
<body>
<main>
<header>
<p class="fq fq-brand"><b>{about.NAME}</b> <span>Batch record review</span></p>
{webview.report_title(title, f"{Path(record.source).name}. Checked on {checked_on()}.")}
</header>
{webview.result_panel(findings, kin)}
{corrections}
{webview.questions(findings, kin["table"])}
<section>
{webview.observations(findings, kin)}
{_charts(kin, t)}
</section>
{webview.sample_table(kin["table"])}
<footer class="fq">
<div class="fq-sign">{lines}</div>
<p class="fq-small">{about.NAME} is a biomanufacturing project by {e(about.AUTHOR)}: {_link(about.GITHUB_URL)} and
{_link(about.LINKEDIN_URL)}. Look of this report: {e(t.label)}.</p>
</footer>
</main>
</body>
</html>
"""


def write_html_report(record, findings, kin, out_dir="data/private", rid=None, theme=None):
    """For the command line: save the page as report.html in a folder of its own. Returns its path."""
    report_dir = Path(out_dir) / "reports" / (rid or run_id(record))
    report_dir.mkdir(parents=True, exist_ok=True)
    path = report_dir / "report.html"
    path.write_text(build_html_report(record, findings, kin, theme), encoding="utf-8")
    return path
