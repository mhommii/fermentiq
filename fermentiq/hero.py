"""The 3D picture on the landing page: the sample record and its review, as a stack of sheets.

Every number in it comes from the review of samples/sample_batch_record.pdf (see picture_facts), so the picture
can never promise something the app doesn't say. It is one HTML document for st.iframe that loads nothing from
outside the app and never sees an uploaded file. The correction is drawn once, when the page opens; people who
turn on "reduce motion" see it finished.
"""

from html import escape
from string import Template

import numpy as np

from .checks import is_correction, page_span
from .html_report import ISSUE_NAMES
from .kinetics import logistic
from .report import verdict

# Handwritten digits as pen strokes, each in a box 10 wide and 16 high.
PEN = {
    "0": "M5.6 1.6C2.4 1.8 1.1 6 1.3 9.4c.2 3.4 1.8 5.4 3.9 5.2 2.9-.3 4-3.8 3.8-7.4C8.8 3.6 7.6 1.3 5 2",
    "1": "M3 4.4C4.2 3.7 5.2 2.8 6 1.6 5.8 6 5.5 10.4 5.2 14.8",
    "2": "M1.6 4.4C2 2.4 3.6 1.4 5.4 1.6c2 .2 2.8 2 2 4C6.4 8.4 3.4 11.4 1.2 14.2c2.4-.5 5-.5 7.8-.1",
    "3": "M1.8 2.8c1.6-1.4 5.4-1.6 5.6.8C7.6 5.8 5.2 7 3.8 7.2c2.6-.2 4.8 1.2 4.6 3.6-.2 3-4.4 4.8-7 2.8",
    "4": "M5.8 1.4C4.6 4.6 2.9 7.6 1 10.2c2.6-.2 5.4-.3 8.2-.2M6.9 6.4c-.2 2.8-.5 5.8-.9 8.6",
    "5": "M8.2 1.7C6.2 1.6 4.4 1.7 2.8 1.9 2.5 3.7 2.2 5.2 1.9 6.8c2.6-1.4 6.2-.6 6.2 3 0 3.8-4.2 5.8-7 4",
    "6": "M7 1.4C3.8 3.4 1.6 7 1.4 10.6c-.1 2.6 1.6 4.2 3.6 4 2.2-.2 3.6-2 3.4-4-.2-2-2-3.2-3.8-2.6-1.4.4-2.6 1.6-3 3",
    "7": "M1.2 2.4c2.4-.2 5-.3 7.4-.4C6.6 6 4.8 10.4 3.6 14.8",
    "8": "M7.4 3.2C6.4 1.2 2.4 1.2 2.2 3.8c-.2 2.8 5.8 4 5.8 7.4 0 4-6.6 4.4-6.8.6-.1-3.4 6-4.8 6.4-8",
    "9": "M7.6 4.4C7 2 3 1.4 2 4.2c-.9 2.6 1 4.4 3 4C7 7.8 8 6 8 4c.1 3.8-.8 7.6-2.6 10.8",
    ".": "M1.3 13.9l.7.6",
}


def picture_facts(record, findings, kin):
    """The few results the picture shows, taken from the review of the sample record."""
    pellets = record.pellets[record.pellets["used"]].head(3)
    signatures = record.signatures
    rows = []
    for _, row in pellets.iterrows():
        cells = []
        for name in ("tube_g", "tube_pellet_g", "pellet_g"):
            sig = signatures[(signatures["table"] == "pellet") & (signatures["sample"] == row["sample"])
                             & (signatures["field"] == name)]
            initials = f"{sig['operator'].iloc[0]} / {sig['verifier'].iloc[0]}" if len(sig) else ""
            cells.append((row[f"raw_{name}"], initials))
        rows.append((int(row["sample"]), cells))
    wrong = findings[(findings["check"] == "pellet_calc") & findings["sample"].isin([sample for sample, _ in rows])]
    wrong = wrong[wrong.apply(is_correction, axis=1)] if len(wrong) else wrong
    fix = None
    if len(wrong):
        sample = wrong["sample"].iloc[0]
        source = pellets[pellets["sample"] == sample].iloc[0]
        fix = {"sample": int(sample), "recorded": wrong["recorded"].iloc[0], "correct": wrong["expected"].iloc[0],
               "sum": f"{source['tube_pellet_g']:.4f} − {source['tube_g']:.4f}"}
    issues = []
    for check, group in findings.groupby("check", sort=False):
        pages = page_span(p for text in group["page"] for p in _pages(text))
        issues.append((str(group["severity"].iloc[0]), ISSUE_NAMES.get(check, check), pages, len(group)))
    counts = findings["severity"].value_counts()
    return {"page": str(pellets["page"].iloc[0]), "organism": record.header.get("organism", ""),
            "equipment": record.header.get("equipment", ""), "rows": rows, "fix": fix, "issues": issues[:4],
            "findings": len(findings), "counts": [(k, int(counts.get(k, 0))) for k in ("critical", "major", "minor")],
            "verdict": verdict(findings)[1], "mu": f"{kin['mu_max']['mu_max_per_h']:.2f}",
            "doubling": f"{kin['mu_max']['doubling_time_min']:.0f}",
            "window": (kin["mu_max"]["first_sample"], kin["mu_max"]["last_sample"]), "chart": _chart(kin)}


def _pages(text):
    for part in str(text).split(", "):
        ends = [int(n) for n in part.split("–") if n.isdigit()]
        yield from range(ends[0], ends[-1] + 1) if ends else ()


def _chart(kin, width=380, height=170):
    """The growth curve as an SVG drawing of the real samples and the real fit."""
    df, fit, mu = kin["table"], kin["logistic"], kin["mu_max"]
    top = max(df["od600"].max(), fit["K_od"]) * 1.1
    x = lambda t: 26 + t / df["t_h"].max() * (width - 40)
    y = lambda od: height - 20 - od / top * (height - 30)
    times = np.linspace(0, df["t_h"].max(), 50)
    curve = " ".join(f"{x(t):.1f},{y(od):.1f}" for t, od in zip(times, logistic(times, fit["K_od"], fit["od0"], fit["r_per_h"])))
    dots = "".join(f"<circle cx='{x(r['t_h']):.1f}' cy='{y(r['od600']):.1f}' r='4.5' class='{'left-out' if r['od_flag'] else 'used'}'/>"
                   for _, r in df.iterrows())
    grid = "".join(f"<line x1='26' x2='{width - 10}' y1='{y(v):.1f}' y2='{y(v):.1f}'/><text x='20' y='{y(v) + 4:.1f}'>{v:g}</text>"
                   for v in (0, 0.5, 1) if v < top)
    hours = "".join(f"<text x='{x(h):.1f}' y='{height - 3}' class='h'>{h} h</text>" for h in range(0, int(df["t_h"].max()) + 1, 2))
    return (f"<svg viewBox='0 0 {width} {height}' aria-hidden='true'><rect x='{x(mu['t_start_h']):.1f}' y='6' "
            f"width='{x(mu['t_end_h']) - x(mu['t_start_h']):.1f}' height='{height - 26}' class='band'/><g class='axis'>{grid}{hours}</g>"
            f"<polyline points='{curve}'/>{dots}</svg>")


def _pen(text):
    """`text` written by hand: one stroke after another."""
    strokes, left = [], 0
    for i, char in enumerate(text):
        if char not in PEN:
            continue
        strokes.append(f"<path d='{PEN[char]}' transform='translate({left} 0)' pathLength='1' style='--n:{i}'/>")
        left += 4 if char == "." else 10
    return f"<svg class='pen' viewBox='-1 -1 {left + 2} 18' style='width:{left * 1.02:.0f}px' aria-hidden='true'>{''.join(strokes)}</svg>"


def _record_sheet(f):
    fix = f["fix"]
    body = []
    for sample, cells in f["rows"]:
        tds = []
        for column, (value, initials) in enumerate(cells):
            if fix and sample == fix["sample"] and column == 2:
                shown = (f"<span class='wrong'>{escape(value)}<svg viewBox='0 0 60 8' preserveAspectRatio='none' aria-hidden='true'>"
                         f"<path d='M1 4.6C14 3.2 34 5.4 59 3' pathLength='1'/></svg></span>{_pen(fix['correct'].split()[0])}")
            else:
                shown = escape(value)
            tds.append(f"<td><div class='entry'>{shown}</div><div class='sig'>Operator/Verifier<br>{escape(initials)}</div></td>")
        body.append(f"<tr><th scope='row'>{sample}</th>{''.join(tds)}</tr>")
    flag = (f"<div class='flag'><b>{escape(fix['sum'])}</b> = {escape(fix['correct'])}</div>") if fix else ""
    return ("<table><thead><tr><th>Sampling #</th><th>Microcentrifuge Tube Weight (g)</th><th>Weight of Tube with Pellet (g)</th>"
            f"<th>Calculated Pellet Weight (g)</th></tr></thead><tbody>{''.join(body)}</tbody></table>{flag}")


def hero_html(f):
    """The picture as one self-contained HTML document. `f` comes from picture_facts()."""
    fix = f["fix"]
    first, last = f["window"]
    found = "".join(f"<li class='{severity}'><i></i><span>{escape(name)}</span><small>page{'' if pages.isdigit() else 's'} {escape(pages)}</small></li>"
                    for severity, name, pages, _ in f["issues"])
    rest = f["findings"] - sum(n for *_, n in f["issues"])
    tally = "".join(f"<li class='{k}'><i></i><b>{n}</b> {k}</li>" for k, n in f["counts"])
    captions = [
        (f"Sample {fix['sample']}'s pellet was written down as {fix['recorded']}. Its two tube weights give {fix['correct']}." if fix
         else f"Page {f['page']} of the sample record."),
        "Every finding names the page it is on and how to correct the entry.",
        f"The growth rate comes from the steepest straight stretch, samples {first} to {last}. Hollow dots were read too close to the instrument's limit, so they are left out.",
        "One overall call, like a reviewer's sign-off.",
    ]
    return TEMPLATE.substitute(
        form_title=f"BATCH RECORD for {escape(f['organism'])} GROWTH in {escape(f['equipment'])}", page=escape(f["page"]),
        record=_record_sheet(f), n=f["findings"], found=found, rest=f"<p>and {rest} more</p>" if rest > 0 else "",
        chart=f["chart"], mu=escape(f["mu"]), doubling=escape(f["doubling"]), verdict=escape(f["verdict"]), tally=tally,
        captions="".join(f"<p{'' if i == 0 else ' hidden'}>{escape(text)}</p>" for i, text in enumerate(captions)))


TEMPLATE = Template("""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>The sample record and its review</title>
<style>
  @font-face { font-family: FiraSans; font-weight: 400; src: url(app/static/fonts/fira-sans-latin-400-normal.woff2); }
  @font-face { font-family: FiraSans; font-weight: 400; src: url(app/static/fonts/fira-sans-greek-400-normal.woff2); unicode-range: U+0370-03FF; }
  @font-face { font-family: FiraSans; font-weight: 400; src: url(app/static/fonts/fira-sans-extra-400-normal.woff2); unicode-range: U+2070-209F, U+2200-22FF; }
  @font-face { font-family: FiraSans; font-weight: 500; src: url(app/static/fonts/fira-sans-latin-500-normal.woff2); }
  @font-face { font-family: FiraSans; font-weight: 500; src: url(app/static/fonts/fira-sans-greek-500-normal.woff2); unicode-range: U+0370-03FF; }
  @font-face { font-family: FiraSans; font-weight: 500; src: url(app/static/fonts/fira-sans-extra-500-normal.woff2); unicode-range: U+2070-209F, U+2200-22FF; }
  @font-face { font-family: FiraSans; font-weight: 700; src: url(app/static/fonts/fira-sans-latin-700-normal.woff2); }
  :root { --w: min(480px, calc(100vw - 140px)); --h: 332px; --step: 30px; --deep: 64px; --paper: #f4f3ef; --ink: #1b2430; --pen: #2456d6; }
  * { box-sizing: border-box; }
  body { margin: 0; background: #0b1120; color: #e6edf5; font: 14px/1.45 FiraSans, system-ui, sans-serif; overflow: hidden; }
  .stage { position: relative; height: calc(var(--h) + 168px); perspective: 1500px; perspective-origin: 60% 20%; }
  .deck { position: absolute; left: 6px; bottom: 44px; width: var(--w); height: var(--h); transform-style: preserve-3d;
    transform: rotateX(calc(9deg + var(--tx, 0deg))) rotateY(calc(-16deg + var(--ty, 0deg))) rotateZ(1deg); transition: transform .3s ease-out; }
  .sheet { position: absolute; inset: 0; border-radius: 3px; transform-style: preserve-3d; cursor: pointer;
    transform: translate3d(calc(var(--d) * var(--step)), calc(var(--d) * -37px), calc(var(--d) * -1 * var(--deep)));
    transition: transform .65s cubic-bezier(.2, .8, .2, 1); box-shadow: 0 18px 40px rgba(3, 7, 18, .55); }
  .sheet > header { height: 36px; display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 0 14px; font-weight: 500; white-space: nowrap; }
  .sheet .in { padding: 6px 14px 14px; transition: opacity .4s; }
  .sheet:not(.front) .in { opacity: 0; }
  .card { background: #121c2e; border: 1px solid #2f4160; }
  .card > header { border-bottom: 1px solid #2f4160; }
  .paper { background: var(--paper); color: var(--ink); font-family: Calibri, Carlito, FiraSans, sans-serif; }
  .paper > header { font-size: 11px; font-weight: 700; overflow: hidden; } .paper > header span:first-child { overflow: hidden; text-overflow: ellipsis; }
  .paper > header span + span { font-weight: 400; }
  .paper .in { padding: 0 12px 12px; }
  table { width: 100%; border-collapse: collapse; table-layout: fixed; text-align: center; }
  th, td { border: 1px solid #39424e; padding: 0; vertical-align: middle; }
  thead th { background: #e2e1dc; font-size: 10.5px; line-height: 1.2; height: 44px; padding: 0 5px; }
  th:first-child { width: 56px; background: #e2e1dc; font-size: 11px; }
  .entry { height: 43px; display: flex; align-items: center; justify-content: center; flex-wrap: wrap; gap: 0 9px; align-content: center;
    font: 16px/1.1 "Times New Roman", "Liberation Serif", Tinos, serif; }
  .sig { border-top: 1px solid #39424e; font-size: 9px; line-height: 1.25; padding: 2px 0 3px; color: #3c4654; }
  .wrong { position: relative; } .wrong svg { position: absolute; left: -4px; top: 5px; width: calc(100% + 8px); height: 8px; overflow: visible; }
  .wrong path, .pen path { fill: none; stroke: var(--pen); stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round;
    stroke-dasharray: 1; vector-effect: non-scaling-stroke; animation: draw .16s linear both; }
  .wrong path { animation-duration: .35s; animation-delay: .9s; }
  .pen { height: 19px; transform: rotate(-3deg); overflow: visible; } .pen path { stroke-width: 1.5; animation-delay: calc(1.45s + var(--n) * .15s); }
  .flag { position: absolute; right: -22px; bottom: -17px; padding: 7px 12px; border-radius: 6px; background: #0e2b2a; border: 1px solid #3ee6b0; color: #3ee6b0;
    font: 500 14px/1.3 FiraSans, system-ui, sans-serif; transform: translateZ(46px); box-shadow: 0 10px 24px rgba(3, 7, 18, .5); animation: land .45s cubic-bezier(.2, .8, .2, 1) .35s both; }
  .flag b { font-weight: 500; color: #e6edf5; }
  .sheet:not(.front) .flag { visibility: hidden; }
  ul { list-style: none; margin: 0; padding: 0; }
  li { display: flex; align-items: center; gap: 10px; }
  li i { width: 10px; height: 10px; border-radius: 50%; flex: none; }
  .critical i { background: #d03b3b; border-radius: 1px; transform: rotate(45deg); } .major i { background: #ec835a; } .minor i { border: 2px solid #fab219; }
  .found li { padding: 11px 0; border-bottom: 1px solid #22304a; font-size: 15px; } .found span { flex: 1; } .found small { color: #a9b6c6; font-size: 13px; }
  .found + p { color: #a9b6c6; margin: 12px 0 0; }
  .growth svg { width: 100%; height: auto; display: block; } .growth .band { fill: #3b8ef0; opacity: .16; }
  .growth .axis line { stroke: #22304a; } .growth text { fill: #a9b6c6; font-size: 11px; text-anchor: end; } .growth .h { text-anchor: middle; }
  .growth polyline { fill: none; stroke: #a9b6c6; stroke-width: 2; } .growth .used { fill: #10a882; stroke: #121c2e; stroke-width: 1.5; }
  .growth .left-out { fill: #121c2e; stroke: #10a882; stroke-width: 2; }
  .growth dl { display: flex; gap: 28px; margin: 6px 0 0; } .growth dt { color: #a9b6c6; font-size: 13px; } .growth dd { margin: 0; font-size: 22px; font-weight: 500; }
  .call { font-size: 30px; font-weight: 700; margin: 26px 0 20px; } .tally li { font-size: 18px; padding: 5px 0; } .tally b { font-weight: 500; min-width: 1.4em; }
  nav { display: flex; flex-wrap: wrap; gap: 8px; padding: 0 6px; }
  button { min-height: 38px; padding: 0 14px; border-radius: 6px; font: inherit; font-size: 14.5px; color: #e6edf5; background: transparent; border: 1px solid #2f4160; cursor: pointer; }
  button:hover { border-color: #5b7196; } button[aria-pressed="true"] { border-color: #3ee6b0; color: #3ee6b0; background: #0e2b2a; }
  button:focus-visible { outline: 2px solid #3ee6b0; outline-offset: 2px; }
  .caption { min-height: 4.4em; padding: 12px 6px 0; color: #a9b6c6; font-size: 15px; max-width: 34em; } .caption p { margin: 0; text-wrap: balance; }
  @keyframes draw { from { stroke-dashoffset: 1; } to { stroke-dashoffset: 0; } }
  @keyframes land { from { opacity: 0; transform: translateZ(120px); } to { opacity: 1; transform: translateZ(46px); } }
  @media (max-width: 480px) {
    :root { --w: calc(100vw - 62px); --step: 12px; --deep: 40px; } thead th { font-size: 9.5px; padding: 0 2px; } .sheet > header { padding: 0 12px; }
    .paper .in { padding: 0 8px 10px; } th:first-child { width: 48px; } .entry { font-size: 15px; } .flag { right: -8px; }
    button { padding: 0 11px; } .growth text { font-size: 15px; }
  }
  @media (prefers-reduced-motion: reduce) { .deck, .sheet, .sheet .in { transition: none; } .wrong path, .pen path, .flag { animation: none; } }
</style>
</head>
<body>
<div class="stage" id="stage">
  <div class="deck" id="deck">
    <section class="sheet paper front" style="--d:0" aria-label="A page of the sample record">
      <header><span>$form_title</span><span>Page $page</span></header><div class="in">$record</div></section>
    <section class="sheet card" style="--d:1" aria-label="Findings">
      <header><span>$n findings</span></header><div class="in"><ul class="found">$found</ul>$rest</div></section>
    <section class="sheet card growth" style="--d:2" aria-label="Growth curve">
      <header><span>Growth curve</span></header><div class="in">$chart
        <dl><div><dt>Growth rate, μmax</dt><dd>$mu h⁻¹</dd></div><div><dt>Doubling time</dt><dd>$doubling min</dd></div></dl></div></section>
    <section class="sheet card" style="--d:3" aria-label="Verdict">
      <header><span>Verdict</span></header><div class="in"><p class="call">$verdict</p><ul class="tally">$tally</ul></div></section>
  </div>
</div>
<nav aria-label="Bring a sheet to the front">
  <button type="button" aria-pressed="true">Record</button><button type="button" aria-pressed="false">Findings</button>
  <button type="button" aria-pressed="false">Growth</button><button type="button" aria-pressed="false">Verdict</button>
</nav>
<div class="caption" id="caption" aria-live="polite">$captions</div>
<script>
(function () {
  var sheets = [].slice.call(document.querySelectorAll(".sheet")), buttons = [].slice.call(document.querySelectorAll("nav button")),
      captions = [].slice.call(document.querySelectorAll("#caption p")), stage = document.getElementById("stage"), deck = document.getElementById("deck");
  function show(chosen) {
    sheets.forEach(function (sheet, i) {
      var depth = (i - chosen + sheets.length) % sheets.length;
      sheet.style.setProperty("--d", depth);
      sheet.classList.toggle("front", depth === 0);
      buttons[i].setAttribute("aria-pressed", String(depth === 0));
      captions[i].hidden = depth !== 0;
    });
  }
  buttons.forEach(function (button, i) { button.addEventListener("click", function () { show(i); }); });
  sheets.forEach(function (sheet, i) { sheet.addEventListener("click", function () { show(i); }); });
  if (window.matchMedia("(hover: hover) and (prefers-reduced-motion: no-preference)").matches) {
    stage.addEventListener("pointermove", function (event) {
      var box = stage.getBoundingClientRect();
      deck.style.setProperty("--ty", ((event.clientX - box.left) / box.width - 0.5) * 10 + "deg");
      deck.style.setProperty("--tx", (0.5 - (event.clientY - box.top) / box.height) * 7 + "deg");
    });
    stage.addEventListener("pointerleave", function () { deck.style.setProperty("--ty", "0deg"); deck.style.setProperty("--tx", "0deg"); });
  }
})();
</script>
</body>
</html>
""")
