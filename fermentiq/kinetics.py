"""Growth kinetics from the batch record's OD600 measurements.

Key idea: in exponential growth, OD = OD0 * e^(mu * t), so ln(OD) vs time is a
straight line whose slope is the specific growth rate mu (1/h).

A result is only given when the readings can carry it: a sample without a time or
an OD600 is left out, a culture that didn't grow has no growth rate, and the fitted
maximum is only used when the culture levelled off.
"""

import numpy as np
import pandas as pd
from scipy.optimize import curve_fit
from scipy.stats import linregress

from .settings import AnalysisSettings

MIN_SAMPLES = 3  # for a straight line through ln(OD600)
MIN_RISE = 1.5  # along that line OD600 has to rise by at least half, or it can be noise in the readings
# The fitted maximum is right within about 3% once the highest reading has reached this share of it.
LEVELLED_OFF = 0.8


def in_order(values):
    """True for the values that surely belong to a series that keeps going up, False for the others (and for NaN).

    One value that breaks the order is left out. If two contradict each other and nothing shows which one is wrong,
    both are left out: a value has to be in every longest rising series.
    """
    n, up_to, onwards = len(values), {}, {}  # how long a rising series can be up to this value, and from it onwards
    known = [i for i in range(n) if not np.isnan(values[i])]
    for i in known:
        up_to[i] = 1 + max((up_to[j] for j in known if j < i and values[j] < values[i]), default=0)
    for i in reversed(known):
        onwards[i] = 1 + max((onwards[j] for j in known if j > i and values[j] > values[i]), default=0)
    longest = max(up_to.values(), default=0)
    place = [up_to[i] if i in up_to and up_to[i] + onwards[i] - 1 == longest else 0 for i in range(n)]
    return [p > 0 and place.count(p) == 1 for p in place]


def growth_table(record, settings=None):
    """One row per sample: its time, best OD value, pH and pellet data, and why the growth results leave it out."""
    settings = settings or AnalysisSettings()
    proc, od, pel = (table[table["used"]] for table in (record.process, record.od, record.pellets))
    df = proc[["sample", "elapsed_min", "time_point_min", "ph_probe", "ph_meter"]].merge(
        od[["sample", "time_point_min", "a_raw_1", "df_1", "a_corrected_1", "a_diluted_1"]], on="sample", how="outer",
        suffixes=("", "_od"),
    ).merge(pel[["sample", "tube_g", "tube_pellet_g", "pellet_g"]], on="sample", how="outer")

    # Clock time is the most trustworthy time source. Where it is missing or can't be right, the recorded time point
    # stands in, if the pages agree on it and it fits between the clock times around it.
    clock, recorded = df["elapsed_min"], df["time_point_min"].fillna(df["time_point_min_od"])
    pages_differ = (recorded - df["time_point_min_od"]).abs() > settings.time_tolerance_min
    fits = ~pages_differ & ~(recorded <= clock.ffill()) & ~(recorded >= clock.bfill())
    time = clock.fillna(recorded.where(fits))
    df["t_min"] = time.where(in_order(time))
    df["t_h"] = df["t_min"] / 60
    df["time_note"] = np.where(clock.isna() & df["t_min"].notna(), "time from the time point", "")

    # Use the dilution-corrected value when the sample was diluted: dilution factor x the diluted reading in the notes,
    # or else the value in the corrected column. The first column holds the reading of the undiluted sample.
    diluted = df["df_1"] > 1
    corrected = (df["df_1"] * df["a_diluted_1"]).where(diluted).fillna(df["a_corrected_1"])
    df["od600"] = corrected.where(df["df_1"] != 1, df["a_raw_1"]).fillna(corrected).fillna(df["a_raw_1"].where(~diluted))
    undiluted = ~diluted & ((df["df_1"] == 1) | (df["od600"] == df["a_raw_1"]))
    df["od_flag"] = np.where(undiluted & (df["od600"] >= settings.od_warning_level), "possibly underestimated", "")
    df["ln_od"] = np.log(df["od600"].where(df["od600"] > 0))

    no_time = np.select([df["t_min"].notna(), pages_differ, clock.notna() | recorded.notna()],
                        ["", "its time differs between pages", "its time is out of order"], "no clear time")
    no_od = np.select([df["ln_od"].notna(), df["od600"].notna(), diluted],
                      ["", "its OD600 isn't above 0", "diluted, but no corrected OD600"], "no clear OD600 reading")
    df["left_out"] = [" and ".join(filter(None, reasons)) for reasons in zip(no_time, no_od)]

    # Recompute pellets from the raw weights; negative values are impossible -> NaN.
    df["pellet_recomputed_g"] = df["tube_pellet_g"] - df["tube_g"]
    df.loc[df["pellet_recomputed_g"] <= 0, "pellet_recomputed_g"] = np.nan
    df["wet_cells_g_per_L"] = df["pellet_recomputed_g"] / (settings.pellet_volume_ml / 1000)
    return df


def interval_rates(df):
    """Specific growth rate between each pair of consecutive samples."""
    rates = pd.DataFrame({
        "from_sample": df["sample"].iloc[:-1].values,
        "to_sample": df["sample"].iloc[1:].values,
        "t_start_h": df["t_h"].iloc[:-1].values,
        "t_end_h": df["t_h"].iloc[1:].values,
        "mu_per_h": np.diff(df["ln_od"]) / np.diff(df["t_h"]),
        "ph_probe_end": df["ph_probe"].iloc[1:].values,
    })
    return rates


def find_mu_max(df, min_points=MIN_SAMPLES, min_r2=0.95):
    """Steepest straight stretch of ln(OD) vs time, using at least `min_points` samples. None if nothing grew."""
    best = None
    n = len(df)
    for size in range(min_points, n + 1):
        for start in range(0, n - size + 1):
            window = df.iloc[start:start + size]
            fit = linregress(window["t_h"], window["ln_od"])
            r2 = fit.rvalue ** 2
            rise = np.exp(fit.slope * (window["t_h"].iloc[-1] - window["t_h"].iloc[0]))
            if r2 >= min_r2 and rise >= MIN_RISE and (best is None or fit.slope > best["mu_max_per_h"]):
                best = {
                    "mu_max_per_h": fit.slope,
                    "ln_od0": fit.intercept,
                    "r2": r2,
                    "first_sample": int(window["sample"].iloc[0]),
                    "last_sample": int(window["sample"].iloc[-1]),
                    "t_start_h": window["t_h"].iloc[0],
                    "t_end_h": window["t_h"].iloc[-1],
                    "n_points": size,
                }
    if best:
        best["doubling_time_min"] = np.log(2) / best["mu_max_per_h"] * 60
    return best


def logistic(t, k, n0, r):
    """Logistic growth: starts at n0, grows at rate r, levels off at k (carrying capacity)."""
    return k / (1 + ((k - n0) / n0) * np.exp(-r * t))


def fit_logistic(df):
    """The logistic curve through the readings, or None when they don't show where the culture levels off."""
    data = df[df["od_flag"] == ""]
    if len(data) < 4:  # three numbers are fitted
        return None
    hours, od = data["t_h"].to_numpy(), data["od600"].to_numpy()  # with pandas columns a fit can take seconds
    highest = od.max()
    try:
        with np.errstate(all="ignore"):
            params, _ = curve_fit(logistic, hours, od, p0=(highest * 1.1, od[0], 1.0), maxfev=10000)
            k, n0, r = params
            ss_res = ((od - logistic(hours, *params)) ** 2).sum()
            ss_tot = ((od - od.mean()) ** 2).sum()
            r2 = 1 - ss_res / ss_tot
    except RuntimeError:  # no curve fits
        return None
    # A curve can follow the readings and still not be growth: it falls (r < 0) or jumps to infinity on its way (n0 < 0).
    if not (r2 >= 0.9 and r > 0 and n0 > 0 and 0.95 * highest <= k <= highest / LEVELLED_OFF):
        return None
    return {"K_od": k, "od0": n0, "r_per_h": r, "r2": r2,
            "n_points": len(data), "excluded_samples": sorted(set(df["sample"]) - set(data["sample"]))}


def label_phases(rates, mu_max):
    """Name each interval by how fast the culture grew compared with mu_max."""
    def phase(mu):
        if mu >= 0.5 * mu_max:
            return "exponential"
        if mu >= 0.1 * mu_max:
            return "deceleration"
        return "stationary" if mu > -0.1 * mu_max else "decline"
    phases = [phase(mu) for mu in rates["mu_per_h"]]
    lag = phases.index("exponential")  # slow intervals before growth takes off
    return rates.assign(phase=["lag"] * lag + phases[lag:])


def analyze(record, settings=None):
    """Every growth result the readings can carry. "mu_max" and "logistic" are None when they can't carry those."""
    settings = settings or AnalysisSettings()
    df = growth_table(record, settings)
    usable = df[df["left_out"] == ""]
    mu = find_mu_max(usable) or find_mu_max(usable, min_r2=0.90)  # relax if no clean exponential stretch
    rates = interval_rates(usable)
    return {"table": df, "mu_max": mu, "logistic": fit_logistic(usable) if mu else None, "settings": settings,
            "rates": label_phases(rates, mu["mu_max_per_h"]) if mu else rates.assign(phase="")}
