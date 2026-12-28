"""The words the page, the reports and the data share: titles, key figures, observations, questions, chart texts."""

import re
from datetime import datetime
from math import isnan, nan

from .checks import page_span
from .kinetics import MIN_SAMPLES

SEVERITY_LABELS = {"critical": "Critical", "major": "Major", "minor": "Minor"}
# What each one means, in the words shown to readers. A record with nothing worse than major gets "Pass with comments".
SEVERITY_MEANINGS = {"critical": "a recorded number is wrong", "major": "a gap a reviewer would ask you to correct",
                     "minor": "a style issue to fix next time"}
# Checks whose "recorded" text is quoted from the form, so it is shown like an entry on paper. The others describe one.
QUOTED = {"missing_reading", "pellet_calc", "pellet_negative", "copied_value", "gram_inconsistent",
          "od_not_diluted", "od_near_saturation", "od_corrected_missing", "od_corrected_calc", "od_corrected_na",
          "time_vs_clock", "temp_deviation", "initials_missing", "self_verified", "initials_unknown", "date_format",
          "units_in_value", "inconsistent_terms"}

# Every ASCII punctuation mark can be backslash-escaped in Markdown; escaping all of them also stops
# Streamlit's own syntax (:red[...], :material/...:, $math$) and links or remote images ![](url).
_MD_SPECIAL = re.compile(r"([!-/:-@\[-`{-~])")
# Web and mail addresses become links even when escaped; an invisible character (word joiner) inside them stops that.
_ADDRESS = re.compile(r"https?(?=:)|www(?=\.)|(?<=\S)(?=@)", re.IGNORECASE)


def md_escape(text):
    """Make text from a PDF show literally in st.markdown: no links, images, formatting or new lines."""
    text = _ADDRESS.sub(lambda match: match[0] + "\u2060", " ".join(str(text).split()))
    return _MD_SPECIAL.sub(r"\\\1", text)


def number(value, digits):
    """A reading for a table, or a dash when the record has none."""
    return "–" if isnan(value) else f"{value:.{digits}f}".replace("-", "−")


def sample_short(sample):
    """'1, 2, 3, 5' -> 'S1–S3, S5'; run-wide findings -> 'Run', the first page -> 'Record'."""
    text = str(sample)
    if not re.fullmatch(r"\d+(, \d+)*", text):
        return {"all": "Run", "-": "Record"}.get(text, text)
    return samples_text(text.split(", "))


def pages(text):
    text = str(text)
    return f"page{'' if text.isdigit() else 's'} {text}"


PH_DROP = 0.5  # a larger fall in pH during the run may have slowed growth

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
    n = {key: int(counts.get(key, 0)) for key in SEVERITY_LABELS}
    summary = f"{n['critical']} critical, {n['major']} major and {n['minor']} minor findings."
    if n["critical"]:
        key, reason = "needs_review", "Resolve the critical findings before this record is accepted."
    elif n["major"] or n["minor"]:
        key, reason = "pass_with_comments", "No critical findings; correct the listed entries in the record."
    else:
        key, summary, reason = "pass", "No findings.", "Every check passed."
    label, color = VERDICTS[key]
    return key, label, color, f"{summary} {reason}"


def run_date(record):
    """The first date that is filled in, as it is written on the form ('' if there is none)."""
    dates = [date for table in (record.process, record.od) for date in table.loc[table["used"], "raw_date"] if date]
    return dates[0] if dates else ""


def run_title(record, kin):
    """What a title is made of: ('E. coli', 'BioFlo 120 BIOREACTOR', 'Group A', '02 Oct 2026')."""
    date = run_date(record)
    try:
        date = datetime.strptime(date, "%d/%m/%y").strftime("%d %b %Y")
    except ValueError:
        pass
    organism = kin["settings"].organism_for(record)
    return organism, record.header.get("equipment", ""), record.header.get("group_id", ""), date


def headline(record, kin):
    """The title of a review and the sentence below it: its first words, the species, are for italics.

    For example 'Group A, 02 Oct 2026', 'E. coli', ' in a BioFlo 120 Bioreactor, 9 samples over 362 minutes.'
    A part that the record doesn't have is left out.
    """
    organism, equipment, group, date = run_title(record, kin)
    species, rest = re.match(r"([A-Z](?:\.|[a-z]+) [a-z]+|)(.*)", organism or "Run", re.S).groups()
    equipment = " ".join(word.capitalize() if word.isupper() and len(word) > 4 else word for word in equipment.split())
    return (", ".join(part for part in (group, date) if part) or "Batch record", species,
            rest + (f" in a {equipment}" if equipment else "") + f", {run_size(kin['table'])}.")


def checked_on():
    """Now, with the time zone: the website's server is in another one than most readers."""
    return f"{datetime.now().astimezone():%d %b %Y, %H:%M\u00a0%Z}"


SIGN_HERE = "Corrections made by, date", "Reviewed by, date"  # under the two lines at the end of a printed report


def run_id(record):
    """e.g. 'group-a_2026-01-15' (group + run date), used for file and folder names."""
    date = run_date(record)
    try:
        date = datetime.strptime(date, "%d/%m/%y").strftime("%Y-%m-%d")
    except ValueError:
        date = date.replace("/", "-")
    group = record.header.get("group_id") or "batch"
    # PDF text becomes a file and folder name: keep only safe characters, so it can't climb out of
    # the output folder ("../"), hide itself (".x") or carry path separators.
    rid = re.sub(r"[^a-z0-9_-]+", "-", f"{group}_{date}".lower()).strip("-_")[:60]
    return rid or "batch"


# ---------- growth results, in words ----------

def samples_text(samples):
    """[1, 2, 3, 5] -> 'S1–S3, S5'"""
    return re.sub(r"\d+", lambda number: f"S{number[0]}", page_span(samples))


def run_minutes(df):
    """Minutes from the first to the last sample. NaN if there is only one, or if nobody knows when the last was taken."""
    return df["t_min"].iloc[-1] or nan


def run_size(df):
    minutes = run_minutes(df)
    return f"{len(df)} sample{'s' * (len(df) != 1)}" + ("" if isnan(minutes) else f" over {minutes:.0f} minutes")


def no_growth_rate(kin):
    """Why this record gives no growth rate: (a few words, a sentence)."""
    usable = (kin["table"]["left_out"] == "").sum()
    if usable < MIN_SAMPLES:
        return "too few usable samples", (f"There is no growth rate to give. It takes at least {MIN_SAMPLES} samples with "
                                          f"both a time and an OD600 reading, and this record has {usable or 'none'}.")
    return "no steady growth", (f"There is no growth rate to give. It takes at least {MIN_SAMPLES} samples in a row in "
                                "which OD600 rises at a steady rate, by at least half in all.")


def still_growing(kin):
    """True when the readings end before the culture levelled off, so nobody knows how high it would have gone."""
    readings, phases = kin["table"].loc[kin["table"]["left_out"] == "", "od600"], kin["rates"]["phase"]
    return (kin["logistic"] is None and phases.isin(["exponential", "deceleration"]).iloc[-1:].any()
            and readings.iloc[-1] == kin["table"]["od600"].max())


KEY_FIGURES = "Growth rate, μmax", "Doubling time", "Maximum OD600"


def key_figures(kin):
    """(value, note) of each of the KEY_FIGURES: a dash and the reason if there is none."""
    df, mu, fit = kin["table"], kin["mu_max"], kin["logistic"]
    rate, doubling = ("–", no_growth_rate(kin)[0]), ("–", "needs a growth rate")
    if mu:
        rate = f"{mu['mu_max_per_h']:.2f} h⁻¹", f"S{mu['first_sample']}–S{mu['last_sample']}, R² {mu['r2']:.3f}"
        doubling = f"{mu['doubling_time_min']:.0f} min", "ln 2 ÷ μmax"
    if fit:
        return rate, doubling, (f"{fit['K_od']:.2f}", f"logistic fit, R² {fit['r2']:.3f}")
    highest = df["od600"].max()
    if isnan(highest):
        note = "no OD600 reading"
    elif still_growing(kin):
        note = "highest reading, still growing"
    elif (df.loc[df["od600"] == highest, "od_flag"] != "").any():
        note = "highest reading, may be too low"
    else:
        note = "highest reading"
    return rate, doubling, (number(highest, 2), note)


def sample_note(row):
    """What a reader has to know about one row of the sample table."""
    note = "; ".join(filter(None, (row["left_out"] and f"left out: {row['left_out']}", row["od_flag"],
                                   row["time_note"])))
    return note[:1].upper() + note[1:]


SAMPLE_COLUMNS = [("Sample", False), ("Time (min)", True), ("OD600", True), ("pH probe", True), ("pH meter", True),
                  ("Wet pellet (mg)", True), ("Note", False)]  # (name, right-aligned?)
SAMPLE_BASIS = "Times come from the clock times. OD600 is the dilution-corrected value where a sample was diluted."


def sample_rows(df):
    """The text of each cell of the sample table."""
    return [(f"S{row['sample']}", number(row["t_min"], 0), number(row["od600"], 3), number(row["ph_probe"], 2),
             number(row["ph_meter"], 2), number(row["pellet_recomputed_g"] * 1000, 1), sample_note(row))
            for _, row in df.iterrows()]


def ph_comparison(df):
    """How far apart the two pH readings are, in a sentence."""
    offset = (df["ph_probe"] - df["ph_meter"]).mean()
    if isnan(offset):
        return "No sample has a reading from both the probe and the bench meter."
    return f"The probe reads {abs(offset):.2f} {'higher' if offset >= 0 else 'lower'} than the bench meter on average."


def interpretation(findings, kin):
    """Plain-language bullet points about the run, based on the results."""
    df, mu, rates = kin["table"], kin["mu_max"], kin["rates"]
    checks = set(findings["check"])
    bullets, slowed = [no_growth_rate(kin)[1]], rates[:0]
    if mu:
        first = rates[rates["phase"] == "exponential"].iloc[0]
        if rates["phase"].iloc[0] == "lag":
            since = f"after a lag of about {first['t_start_h']:.1f} h"
        elif df["left_out"].iloc[0]:  # nobody knows what happened before the first usable sample
            since = f"from sample {first['from_sample']} on"
        else:
            since = "from the start (no visible lag phase)"
        bullets = [f"The culture grew exponentially {since}, at μmax ≈ {mu['mu_max_per_h']:.2f} h⁻¹ "
                   f"(doubling every ~{mu['doubling_time_min']:.0f} min)."]
        slowed = rates[(rates["t_start_h"] >= mu["t_end_h"] - 1e-9) & (rates["phase"] != "exponential")]
    if len(slowed):
        s = slowed.iloc[0]
        start, then, end = df["ph_probe"].iloc[0], s["ph_probe_end"], df["ph_probe"].iloc[-1]
        bullet = (f"Growth first slowed between samples {s['from_sample']} and {s['to_sample']} "
                  f"(≈ {s['t_start_h']:.1f}–{s['t_end_h']:.1f} h)")
        if isnan(start + then + end):  # a pH reading is missing from the record
            bullets.append(f"{bullet}.")
        else:
            bullets.append(
                f"{bullet}, when the probe pH was {then:.2f}. pH went from {start:.1f} to {end:.1f} by the end of "
                "the run." + (" If pH wasn't controlled, acidification may have limited growth. A pH-controlled run "
                              "would test this." if start - end > PH_DROP else ""))
    if still_growing(kin):
        bullets.append(f"The culture was still growing at sample {rates['to_sample'].iloc[-1]}, so its maximum OD600 "
                       "isn't known yet.")
    left_out = df[df["left_out"] != ""].groupby("left_out", sort=False)["sample"]
    if len(left_out):
        bullets.append("Left out of the growth results: "
                       + "; ".join(f"{samples_text(samples)} ({reason})" for reason, samples in left_out) + ".")
    if (df["od_flag"] != "").any():
        bullet = "Samples flagged \"possibly underestimated\" were read near the spectrophotometer's limit without dilution."
        if len(rates):
            bullet += (" Growth rates for intervals touching them are unreliable"
                       + (", so they were excluded from the logistic fit." if kin["logistic"] else "."))
        bullets.append(bullet)
    if "pellet_vs_od" in checks:
        bullets.append("Pellet weights don't follow OD, so they can't be used as a biomass measurement in this run.")
    return "\n".join(f"- {b}" for b in bullets)


def questions_for_review(findings, df):
    """Turn findings into questions to bring to the professor / group."""
    def rows(check):
        return findings[findings["check"] == check]

    questions = []
    if len(rows("missing_reading")):
        questions.append("Does a logbook or an instrument file have the readings that are missing or unclear in the "
                         "record?")
    for _, f in rows("time_cross_page").iterrows():
        questions.append(f"Sample {f['sample']}: which time is correct, {f['recorded']} or {f['expected']}?")
    for _, f in rows("pellet_negative").iterrows():
        questions.append(f"Sample {f['sample']}: what were the real tube weights? "
                         "The tube + pellet weighs less than the empty tube.")
    if len(rows("od_near_saturation")):
        questions.append("What is our spectrophotometer's linear range? Should we dilute earlier than A = 1.0?")
    if len(rows("ph_offset")):
        questions.append("When were the bioreactor pH probe and the bench pH meter last calibrated, and which do we trust?")
    ph = df["ph_probe"].dropna()
    if len(ph) and ph.iloc[0] - ph.min() > PH_DROP:
        questions.append(f"pH fell from {ph.iloc[0]:.1f} to {ph.min():.1f} without control. "
                         "What in the medium caused the acidification, and could it have slowed growth?")
    if len(rows("od_replicate_missing")):
        questions.append("Why was the replicate #2 absorbance not measured?")
    unknown = ", ".join(rows("initials_unknown")["recorded"])
    if unknown:
        questions.append(f"Who do these initials belong to (not on the member list): {unknown}?")
    return "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1)) or "None. No open questions."


# ---------- charts, in words ----------

def pellet_correlation(kin):
    """How closely the pellet weights follow OD600 (1 is perfect). NaN with fewer than three samples."""
    df = kin["table"].dropna(subset=["ln_od", "pellet_recomputed_g"])
    return df["od600"].corr(df["pellet_recomputed_g"]) if len(df) > 2 else nan


def chart_texts(kin):
    """What is said about each of charts.ALL_CHARTS: its title, what it shows, and a description for screen readers."""
    df, mu, fit, r = kin["table"], kin["mu_max"], kin["logistic"], pellet_correlation(kin)
    hollow = df.loc[(df["od_flag"] != "") & (df["left_out"] == ""), "sample"]
    near_limit = (f" Hollow dots ({samples_text(hollow)}) are too close to the instrument's limit"
                  + (" to be used." if fit else " and probably too low.")) if len(hollow) else ""
    return {
        "growth_curve": ("Growth curve", f"OD600 over time{', with the logistic fit' if fit else ''}.{near_limit}",
                         "OD600 over time" + " with the logistic fit" * bool(fit)),
        "specific_growth_rate": (
            "Where the growth rate comes from", "On a log scale, exponential growth is a straight line. "
            + ("Its steepest stretch gives μmax." if mu else
               f"No stretch of {MIN_SAMPLES} or more samples is straight and steep enough to give μmax."),
            "ln OD600 over time" + " with the line that gives the growth rate" * bool(mu)),
        "ph": ("pH during the run", ph_comparison(df), "pH from the bioreactor probe and the bench meter over time"),
        "pellet_vs_od": ("Pellet weight against OD600",
                         f"Wet pellet from {kin['settings'].pellet_volume_ml:g} mL of culture. If it measured cells, "
                         "the dots would climb from left to right"
                         + ("." if isnan(r) else f" (correlation r = {number(r, 2)})."),
                         "Wet pellet weight against OD600 for each sample"),
    }
