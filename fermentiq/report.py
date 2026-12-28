"""Shared report text: run ids, plain-language observations and questions for review."""

import re
from datetime import datetime

# Every ASCII punctuation mark can be backslash-escaped in Markdown; escaping all of them also stops
# Streamlit's own syntax (:red[...], :material/...:, $math$) and links or remote images ![](url).
_MD_SPECIAL = re.compile(r"([!-/:-@\[-`{-~])")
# Web and mail addresses become links even when escaped; an invisible character (word joiner) inside them stops that.
_ADDRESS = re.compile(r"https?(?=:)|www(?=\.)|(?<=\S)(?=@)", re.IGNORECASE)


def md_escape(text):
    """Make text from a PDF show literally in st.markdown: no links, images, formatting or new lines."""
    text = _ADDRESS.sub(lambda match: match[0] + "\u2060", " ".join(str(text).split()))
    return _MD_SPECIAL.sub(r"\\\1", text)


def sample_sort_key(sample):
    """Sort key for grouping findings by sample: '3' or '3, 4' -> 3; run-wide findings ('all', '-') go last."""
    head = str(sample).split(",")[0].strip()
    return int(head) if head.isdigit() else 10_000


def sort_by_sample(findings, label):
    """Findings in sample order (run-wide last), each sample's findings together, most severe first.

    The full label is the second key so "3" and "3, 4" (same first sample) never interleave.
    """
    return (findings.assign(_order=findings["sample"].map(sample_sort_key), _label=findings["sample"].map(label))
            .sort_values(["_order", "_label", "severity"], kind="stable").drop(columns=["_order", "_label"]))


def md_list(markdown_lines, numbered=False):
    """Rebuild a '- item' or '1. item' list from report.py with every item escaped (same split as the HTML)."""
    items = [line.lstrip("-0123456789. ").strip() for line in markdown_lines.splitlines()]
    items = [md_escape(item) for item in items if item]
    return "\n".join(f"{i}. {item}" if numbered else f"- {item}" for i, item in enumerate(items, start=1))


SEVERITIES = ["critical", "major", "minor"]

# Overall verdict shown at the top of every report: label and the severity whose color it uses.
VERDICTS = {
    "needs_review": ("Needs review", "critical"),
    "pass_with_comments": ("Pass with comments", "major"),
    "pass": ("Pass", None),
}


def verdict(findings):
    """One overall call for the record, like a QA reviewer's sign-off.

    Any critical finding -> Needs review; only major or minor findings -> Pass with comments;
    no findings -> Pass. Returns (key, label, color severity or None, one-sentence reason).
    """
    counts = findings["severity"].value_counts()
    n = {k: int(counts.get(k, 0)) for k in SEVERITIES}
    summary = f"{n['critical']} critical, {n['major']} major and {n['minor']} minor findings."
    if n["critical"]:
        key, reason = "needs_review", "Resolve the critical findings before this record is accepted."
    elif n["major"] or n["minor"]:
        key, reason = "pass_with_comments", "No critical findings; correct the listed entries in the record."
    else:
        key, summary, reason = "pass", "No findings.", "Every check passed."
    label, color = VERDICTS[key]
    return key, label, color, f"{summary} {reason}"


def run_id(record):
    """e.g. 'group-a_2026-01-15' (group + run date), used for file and folder names."""
    date = record.process.loc[record.process["used"], "raw_date"].iloc[0]
    try:
        date = datetime.strptime(date, "%d/%m/%y").strftime("%Y-%m-%d")
    except ValueError:
        date = date.replace("/", "-")
    group = record.header.get("group_id") or "batch"
    # PDF text becomes a file and folder name: keep only safe characters, so it can't climb out of
    # the output folder ("../"), hide itself (".x") or carry path separators.
    rid = re.sub(r"[^a-z0-9_-]+", "-", f"{group}_{date}".lower()).strip("-_")[:60]
    return rid or "batch"


# ---------- report ----------

def interpretation(findings, kin):
    """Plain-language bullet points about the run, based on the results."""
    df, mu, rates = kin["table"], kin["mu_max"], kin["rates"]
    checks = set(findings["check"])
    lag = "from the start (no visible lag phase)" if rates["phase"].iloc[0] == "exponential" \
        else f"after a lag of about {rates['t_end_h'].iloc[0]:.1f} h"
    bullets = [f"The culture grew exponentially {lag}, at μmax ≈ {mu['mu_max_per_h']:.2f} h⁻¹ "
               f"(doubling every ~{mu['doubling_time_min']:.0f} min)."]

    slowed = rates[(rates["t_start_h"] >= mu["t_end_h"] - 1e-9) & (rates["phase"] != "exponential")]
    if len(slowed):
        s = slowed.iloc[0]
        bullets.append(
            f"Growth first slowed between samples {s['from_sample']} and {s['to_sample']} "
            f"(≈ {s['t_start_h']:.1f}–{s['t_end_h']:.1f} h), when the probe pH was {s['ph_probe_end']:.2f}. "
            f"pH went from {df['ph_probe'].iloc[0]:.1f} to {df['ph_probe'].iloc[-1]:.1f} by the end of the run. "
            "If pH wasn't controlled, acidification may have limited growth. A pH-controlled run would test this.")
    if "od_near_saturation" in checks:
        bullets.append("Samples flagged \"possibly underestimated\" were read near the spectrophotometer's limit "
                       "without dilution. Growth rates for intervals touching them are unreliable, so they were "
                       "excluded from the logistic fit.")
    if "pellet_vs_od" in checks:
        bullets.append("Pellet weights don't follow OD, so they can't be used as a biomass measurement in this run.")
    return "\n".join(f"- {b}" for b in bullets)


def questions_for_review(findings, df):
    """Turn findings into questions to bring to the professor / group."""
    def rows(check):
        return findings[findings["check"] == check]

    questions = []
    for _, f in rows("time_cross_page").iterrows():
        questions.append(f"Sample {f['sample']}: which time is correct, {f['recorded']} or {f['expected']}?")
    for _, f in rows("pellet_negative").iterrows():
        questions.append(f"Sample {f['sample']}: what were the real tube weights? "
                         "The tube + pellet weighs less than the empty tube.")
    if len(rows("od_near_saturation")):
        questions.append("What is our spectrophotometer's linear range? Should we dilute earlier than A = 1.0?")
    if len(rows("ph_offset")):
        questions.append("When were the bioreactor pH probe and the bench pH meter last calibrated, and which do we trust?")
    ph_drop = df["ph_probe"].iloc[0] - df["ph_probe"].min()
    if ph_drop > 0.5:
        questions.append(f"pH fell from {df['ph_probe'].iloc[0]:.1f} to {df['ph_probe'].min():.1f} without control. "
                         "What in the medium caused the acidification, and could it have slowed growth?")
    if len(rows("od_replicate_missing")):
        questions.append("Why was the replicate #2 absorbance not measured?")
    unknown = ", ".join(rows("initials_unknown")["recorded"])
    if unknown:
        questions.append(f"Who do these initials belong to (not on the member list): {unknown}?")
    return "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1)) or "None. No open questions."
