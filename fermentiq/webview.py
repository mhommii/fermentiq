"""The app's own HTML pieces, with their styles. Every function returns a string for st.html.

Text that can come from a PDF goes through e() (html.escape).
"""

from html import escape

from .checks import CHECK_TABLES
from .html_report import ISSUE_NAMES, SEVERITY_LABELS

STYLE = """<style>
:root { --fq-mint: #3ee6b0; --fq-ink: #e6edf5; --fq-ink2: #a9b6c6; --fq-line: #22304a; }

/* page frame */
[data-testid="stMainBlockContainer"] { max-width: 1240px; margin-inline: auto; padding-bottom: 3rem; }
@media (min-width: 641px) {
  [data-testid="stMainBlockContainer"] { padding-inline: 2rem; }
  [data-testid="stHeaderLogoContainer"] { margin-left: max(2rem, calc((100vw - 1240px) / 2 + 2rem)); }
}
button[kind="primary"], button[kind="primary"] p, button[kind="primary"] span { color: #04261b; font-weight: 500; }
.st-key-landing h1 { font-size: clamp(2.125rem, 1.4rem + 2.1vw, 3.125rem); line-height: 1.08;
  letter-spacing: -0.015em; text-wrap: balance; padding: 0 0 .75rem; }
.st-key-landing .fq-lede { font-size: 1.125rem; line-height: 1.55; color: var(--fq-ink2); max-width: 34em; }
.st-key-picture { min-height: 580px; }
@media (min-width: 901px) { .st-key-pitch { padding-top: 2.5rem; } }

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

/* rest of the landing page */
.fq-key { color: var(--fq-ink2); margin-top: .35rem !important; }
.fq-key .fq-mark { margin: 0 .35em 0 .6em; }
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

@media (max-width: 900px) { .fq-checks { grid-template-columns: 1fr 1fr; } }
@media (max-width: 640px) {
  .st-key-picture { margin-top: -2rem; min-height: 540px; }
  .fq-checks, .fq-two { grid-template-columns: 1fr; }
}
</style>"""


def e(value):
    return escape(str(value))


def mark(severity):
    return f"<span class='fq-mark {e(severity or '')}'></span>"


TABLE_NAMES = {"process": "Process table", "pellet": "Pellet and Gram stain table", "od": "OD600 table",
               "": "Initials, dates and header"}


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
    key = ("<p class='fq-key'>Each mark is a problem found in the sample record:"
           + "".join(f" {mark(severity)}{severity}" for severity in SEVERITY_LABELS) + "</p>") if found else ""
    return (f"<section class='fq'><h2>{len(ISSUE_NAMES)} checks on every record</h2>{key}"
            f"<div class='fq-checks'>{''.join(columns)}</div></section>")
